/* Test / ODI workbooks: shared data access, match state, the simulator sheet and result renderers (window.CK).
   The page sets window.CRICKET_FMT = 'test' | 'odi' before loading this file; sheets.js builds the workbook. */
(function () {
'use strict';
const S = Sheets, h = S.h, F = S.fmt;
const FMT = window.CRICKET_FMT === 'odi' ? 'odi' : 'test', isTest = FMT === 'test';
const CK = window.CK = { FMT, isTest };
const isNum = v => typeof v === 'number' && isFinite(v);
CK.isNum = isNum;
CK.PH = isTest ? ['nb', 'mid', 'old'] : ['pp', 'mid', 'death'];
CK.PH_LABEL = isTest ? ['New ball', 'Middle', 'Old ball'] : ['Powerplay', 'Middle', 'Death'];
CK.PH_HINT = isTest ? ['Overs 1–20 of each ball', 'Overs 21–55 of each ball', 'Overs 56–80 of each ball'] : ['Overs 1–10', 'Overs 11–40', 'Overs 41–50'];
CK.ROLE = { open: 'Opener', top: 'Top order', middle: 'Middle order', lower: 'Lower order', nine: 'Lower order', tail: 'Tail', eleven: 'Tail' };
CK.BROLE = { pace_part: 'Part-time pace', pace_reg: 'Support pace', pace_front: 'Frontline pace', spin_part: 'Part-time spin', spin_reg: 'Support spin', spin_front: 'Frontline spin' };
CK.TYPES = [['pace_R', 'Right-arm pace'], ['pace_L', 'Left-arm pace'], ['OB', 'Off-spin'], ['LB', 'Leg-spin'], ['SLA', 'Slow left-arm'], ['SLW', 'Left-arm wrist spin']];
CK.SIM_WORKERS = 4; CK.SIM_SEED = 7;

/* ════════ odds mode (American default, decimal toggle) ════════ */
let oddsMode = 'american';
try { const m = localStorage.getItem('cricket.odds'); if (m === 'decimal' || m === 'american') oddsMode = m; } catch (e) { /* storage blocked */ }
const oddsViews = [];
CK.odds = {
  get mode() { return oddsMode; },
  set(m) {
    if (m === oddsMode) return;
    oddsMode = m; try { localStorage.setItem('cricket.odds', m); } catch (e) { /* ignore */ }
    for (let i = oddsViews.length - 1; i >= 0; i--) { const v = oddsViews[i]; if (!v.el.isConnected) { oddsViews.splice(i, 1); continue; } try { v.fn(m); } catch (e) { console.error(e); } }
  },
  bind(el, fn) { oddsViews.push({ el, fn }); },
};
/** fair (no-vig) price of a probability in the current odds mode */
const fp = CK.fp = p => !(p > 0 && p < 1) ? '–' : oddsMode === 'decimal' ? F.dec(p, 2) : F.american(p);
/** the same price for a CSV file: plain signs, nothing where there is none */
CK.csvPrice = p => { const s = fp(p); return s === '–' ? '' : s.replace('\u2212', '-'); };
const pc = (p, d = 1) => isNum(p) ? F.pct(p, d) : '–';

/* ════════ data ════════ */
const D = CK.D = { names: new Map(), roles: new Map() };
CK.load = () => CK._l || (CK._l = Promise.all([S.load('data/players.json'), S.load('data/teams.json'), S.load('data/venues.json'),
  S.load.optional('data/schedule.json'), S.load.optional('data/ids.json')]).then(([P, T, V, SCH, IDS]) => {
  D.P = P; D.players = P.players || []; D.pById = new Map(D.players.map(p => [p.id, p]));
  if (IDS && IDS.names) for (const id in IDS.names) D.names.set(id, IDS.names[id]);
  D.players.forEach(p => D.names.set(p.id, p.name));
  D.T = T; D.teams = T.teams || []; D.tByName = new Map(D.teams.map(t => [t.name, t])); D.tByShort = new Map(D.teams.map(t => [t.short, t]));
  D.regionOf = T.region_of || {};
  D.teams.forEach(t => (t.squad || []).forEach(s => { if (!D.names.has(s.id)) D.names.set(s.id, s.name); }));
  D.V = V; D.venues = V.venues || []; D.vById = new Map(D.venues.map(v => [v.venue, v])); D.countries = V.countries || [];
  D.SCH = SCH || { fixtures: [] }; D.fixtures = D.SCH.fixtures || []; D.fxById = new Map(D.fixtures.map(f => [String(f.id), f]));
  const known = lu => { if (!lu) return; for (const id in lu.names || {}) if (!D.names.has(id)) D.names.set(id, lu.names[id]); for (const id in lu.roles || {}) D.roles.set(id, lu.roles[id]); };
  // a side that has played since the ball-by-ball data ended: what the schedule build expects of it now (models/intl/recent.py)
  const sides = D.SCH.sides || {};
  for (const t in sides) { const T0 = D.tByName.get(t); if (T0 && sides[t].last_match > T0.last_match) { Object.assign(T0, sides[t]); known(T0.default); known(T0.usual); [T0.usual_in, T0.default_in].forEach(x => Object.values(x || {}).forEach(known)); } }
  D.fixtures.forEach(f => ['A', 'B'].forEach(k => known(f.lineups && f.lineups[k])));
  return D;
}));
CK.loadSimParams = () => CK._sp || (CK._sp = S.load('data/sim_params.json').then(sp => { D.captain = !!sp.captain; return sp; }));
CK.team = k => k == null ? null : D.tByName.get(k) || D.tByShort.get(k) || D.tByShort.get(String(k).toUpperCase()) || null;
CK.short = k => { const t = CK.team(k); return t ? t.short : (k ? String(k) : '—'); };
CK.pname = id => D.names.get(id) || String(id);
CK.player = id => D.pById.get(id) || null;
CK.venueName = id => { const v = D.vById.get(id); return v ? v.name : String(id || ''); };
/** the lineup a side would be expected to pick today: its last XI when it has just played, else its usual XI (models/intl/team.py) */
CK.lineupFor = (t, country) => {
  const usual = t.usual && (Date.now() - Date.parse(t.last_match + 'T00:00:00Z')) / 864e5 > (D.T.fresh_days || 0), there = usual ? t.usual_in : t.default_in;
  return (country && (there || {})[D.regionOf[country] || 'other']) || (usual ? t.usual : t.default);
};
CK.basis = lu => lu.from_match ? `most recent XI (${lu.date}, ${lu.country})${lu.balanced ? ', with the spinners sides pick in this part of the world' : ''}` : `usual XI (most picked over the side's last matches, to ${lu.date})`;
const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'], MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const dateStr = s => { if (!s) return ''; const d = new Date(s + 'T00:00:00Z'); return isNaN(d) ? s : `${DAYS[d.getUTCDay()]} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`; };
CK.dateStr = dateStr;
/** where a fixture stands by the reader's clock ('pre', 'in' or 'over'): the file may be hours older than the first ball */
CK.phase = f => { const now = Date.now(); return f.status !== 'in' && !(now >= Date.parse(f.start_utc)) ? 'pre' : now > Date.parse(f.end_utc) ? 'over' : 'in'; };

/* ════════ the published win chances ════════ */
/** the simulator's chances averaged with a results-only Elo rating on the log-odds, as the Schedule's are (models/intl/elo_blend.py):
    {A, B, elo}, or null where the schedule build does not blend. Elo knows the sides and the ground's country, not the XI, toss or pitch */
CK.blend = (pA, pB, s) => {
  const E = D.SCH.elo, a = s.a.name, b = s.b.name;
  if (!E || !E.weight || !(pA > 0) || !(pB > 0) || (E.not_between && E.not_between.includes(a) && E.not_between.includes(b))) return null;
  const ra = E.ratings[a] != null ? E.ratings[a] : E.other, rb = E.ratings[b] != null ? E.ratings[b] : E.other;
  if (ra == null || rb == null) return null;
  const lo = p => Math.log(p / (1 - p)), elo = 1 / (1 + Math.pow(10, -(ra + (s.home === 'A' ? E.H : s.home === 'B' ? -E.H : 0) - rb) / 400));
  const t = 1 / (1 + Math.exp(-((1 - E.weight) * lo(pA / (pA + pB)) + E.weight * lo(elo))));
  return { A: (pA + pB) * t, B: (pA + pB) * (1 - t), elo };
};
/** a side's chance to win a fixture of the schedule. ODIs: with half the chance of a tie, which a Super Over settles */
CK.fxWin = (f, k) => f.proj ? f.proj['p_' + k] + (isTest ? 0 : (f.proj.p_tie || 0) / 2) : null;

/* ════════ distributions from raw simulator counts ════════ */
const distOf = CK.distOf = (hist, off = 0) => { const rows = []; (hist || []).forEach((c, i) => { if (c > 0) rows.push([i - off, c]); }); return rows.length ? S.dist.fromPmf(rows) : null; };
const hmerge = (a, b) => { const o = (a || []).slice(); (b || []).forEach((c, i) => { o[i] = (o[i] || 0) + c; }); return o; };

/* ════════ match state (URL <-> lineups) ════════ */
const planStr = plan => plan.map(x => `${x.id}:${CK.PH.map(k => +(+x[k] || 0).toFixed(1)).join('_')}`).join(',');
const parsePlan = s => (s || '').split(',').filter(Boolean).map(t => { const i = t.lastIndexOf(':'), id = t.slice(0, i), q = t.slice(i + 1).split('_').map(Number), o = { id }; CK.PH.forEach((k, j) => { o[k] = q[j] || 0; }); return o; }).filter((x, i, a) => x.id && a.findIndex(y => y.id === x.id) === i);
const planTotal = x => CK.PH.reduce((s, k) => s + (+x[k] || 0), 0);
CK.planStr = planStr;
/** Tests: how a man's share of the overs in each phase moves in a part of the world, by what sides bowl there (models/intl/plans.py).
    g = {country, home}: the ground, and whether his side is at home; null for a plan with no ground in it */
CK.groundFactor = (id, g) => {
  const Q = isTest && D.T.spin_factors, p = CK.player(id);
  const spin = p && p.bowl_group ? p.bowl_group === 'spin' : /^spin/.test((D.roles.get(id) || {}).bowl || '');
  return Q && spin && g && g.country ? Q[D.regionOf[g.country] || 'other'][g.home ? 'home' : 'away'] : [1, 1, 1];
};
/** a plan made for one ground, moved to another */
CK.groundPlan = (plan, from, to) => {
  let moved = false;
  const q = plan.map(x => { const a = CK.groundFactor(x.id, from), b = CK.groundFactor(x.id, to), o = { id: x.id }; CK.PH.forEach((k, i) => { if (a[i] !== b[i]) moved = true; o[k] = (+x[k] || 0) * b[i] / a[i]; }); return o; });
  if (!moved) return plan.map(x => Object.assign({}, x));
  CK.PH.forEach(k => { const t = q.reduce((s, x) => s + x[k], 0); q.forEach(x => { x[k] = t > 0 ? Math.round(1000 * x[k] / t) / 10 : 0; }); });
  return q;
};
const ODI_NEED = [10, 30, 10];
/** the most one man can bowl of a phase: every other over, and ten overs in all in an ODI. Tests: per cent of the side's overs */
CK.PH_MAX = isTest ? [50, 50, 50] : [5, 10, 5];
/** what is wrong with a plan. usual: its numbers are usual overs that the simulated captain starts from (sim_params.captain) and each
    phase is scaled to its overs, so they need not add up; else an ODI plan is whole overs that must fill fifty */
CK.checkPlan = (plan, order, usual) => {
  const tot = CK.PH.map(k => plan.reduce((s, x) => s + (+x[k] || 0), 0)), errs = [];
  const active = plan.filter(x => planTotal(x) > 0);
  active.forEach(x => { if (!order.includes(x.id)) errs.push(`${CK.pname(x.id)} is not in the XI`); });
  active.forEach(x => CK.PH.forEach((k, i) => {   // each phase is scaled to its overs, but for an ODI plan of whole overs
    const v = isTest || usual ? (+x[k] || 0) * (isTest ? 100 : ODI_NEED[i]) / (tot[i] || 1) : +x[k] || 0;
    if (v > CK.PH_MAX[i] + 0.05) errs.push(`${CK.pname(x.id)} has ${isTest ? F.num(v, 0) + '%' : F.num(v, v % 1 ? 1 : 0)} of the ${CK.PH_LABEL[i].toLowerCase()} overs (${isTest ? 'no one can bowl more than every other over' : 'the most one man can bowl is ' + CK.PH_MAX[i]})`);
  }));
  if (isTest || usual) CK.PH.forEach((k, i) => { if (plan.filter(x => +x[k] > 0).length < 2) errs.push(`${CK.PH_LABEL[i].toLowerCase()} needs at least two bowlers with a share`); });
  else {
    active.forEach(x => { if (planTotal(x) > 10) errs.push(`${CK.pname(x.id)} has ${planTotal(x)} overs (max 10)`); });
    tot.forEach((v, i) => { if (v !== ODI_NEED[i]) errs.push(`${CK.PH_LABEL[i].toLowerCase()} has ${v} of ${ODI_NEED[i]} overs`); });
  }
  if (!isTest && active.length < 5) errs.push('at least 5 bowlers are needed');
  return { tot, errs };
};
/** what a bowler bowls in the place of another: the other's overs, by phase as he usually bowls (models/intl/schedule.py, swap_plan).
    had: the other's row of the plan */
CK.bowls = id => { const p = CK.player(id); return !!(p && p.bowl && p.bowl.role && !/part/.test(p.bowl.role)); };
const TYPE_MIX = isTest ? { pace: [0.325, 0.394, 0.281], spin: [0.074, 0.558, 0.368] } : { pace: [0.25, 0.5, 0.25], spin: [0.05, 0.85, 0.10] };
CK.takeOver = (had, out, id) => {
  const E = isTest ? [20 / 80, 35 / 80, 25 / 80] : [1, 1, 1], by = CK.PH.map((k, i) => (+had[k] || 0) * E[i]), all = by.reduce((a, x) => a + x, 0);
  const type = q => (CK.player(q) || {}).bowl_group, p = CK.player(id), w = (p && p.bowl) || {}, was = type(out) || type(id) || 'pace', is = type(id) || was, o = {};
  let mix = is === was && all > 0 ? by.map(x => x / all) : TYPE_MIX[is];
  if (w.phase_mix && w.phase_mix.some(x => x > 0)) { const n = (w.career && w.career.balls) || 0, a = n / (n + 1500), t = w.phase_mix.reduce((x, y) => x + y, 0); mix = mix.map((m, i) => a * w.phase_mix[i] / t + (1 - a) * m); }
  CK.PH.forEach((k, i) => { const v = Math.min(CK.PH_MAX[i], all * mix[i] / E[i]); o[k] = isTest || D.captain ? +v.toFixed(1) : Math.round(v); });
  return o;
};
/** engine roles for a player the simulator has no rating for */
function rolesFor(ids, SP) {
  const out = {};
  ids.forEach((id, k) => {
    if (SP.batters[id] && SP.bowlers[id]) return;
    const p = CK.player(id), r = D.roles.get(id) || {};
    const slot = ['open', 'open', 'top', 'top', 'middle', 'middle', 'middle', 'lower', 'nine', 'tail', 'eleven'][Math.min(k, 10)];
    out[id] = { bat: r.bat || (p && p.bat && p.bat.role) || slot, bowl: r.bowl || (p && p.bowl && p.bowl.role) || (p && p.bowl_group === 'spin' ? 'spin_' : 'pace_') + (k < 5 ? 'part' : k < 7 ? 'reg' : 'front'), hand: r.hand || (p && p.bat_hand) || 'R' };
    if (r.sub) out[id].sub = r.sub;   // what he bowls, where the schedule build knew it
    if (r.own) out[id].own = r.own;   // what his age and his records in other cricket are worth
  });
  return out;
}
const GROUND_NEUTRAL = 'n';
/** resolve the Match sheet's URL state into teams, ground, lineups and options */
CK.matchState = (sheet, SP) => {
  const fx = D.fxById.get(String(sheet.get('fx') || '')) || null, fxOk = fx && fx.modelled, fxGone = !!sheet.get('fx') && !fx;
  const T = D.teams;
  let a = CK.team(sheet.get('a')) || (fxOk && CK.team(fx.A)) || T[0], b = CK.team(sheet.get('b')) || (fxOk && CK.team(fx.B)) || T[1];
  if (a === b) b = T.find(t => t !== a);
  const custom = !fxOk || a.name !== fx.A || b.name !== fx.B;
  // ground: 'v:<venue id>', 'c:<host country>' or 'n' (neutral, average full-member conditions)
  const fxGround = fxOk ? (fx.venue ? 'v:' + fx.venue : (fx.env_known ? 'c:' + fx.country : GROUND_NEUTRAL)) : null;
  let g = sheet.get('g') || (!custom && fxGround) || (SP.env[a.name] ? 'c:' + a.name : GROUND_NEUTRAL);
  let venue = null, country = null;
  if (g.startsWith('v:') && SP.venues[g.slice(2)]) { venue = g.slice(2); country = SP.venues[venue].country; }
  else if (g.startsWith('c:') && SP.env[g.slice(2)]) country = g.slice(2);
  else g = GROUND_NEUTRAL;
  const home = country === a.name ? 'A' : country === b.name ? 'B' : null;
  const side = (k, t) => {
    const K = k === 'a' ? 'A' : 'B', d0 = !custom ? fx.lineups[K] : CK.lineupFor(t, country);
    const def = Object.assign({}, d0, { plan: CK.groundPlan(d0.plan, custom ? null : { country: fx.country, home: fx.home === K }, { country, home: home === K }) });
    const asked = (sheet.get(k + 'o') || '').split(',').filter(Boolean), eleven = asked.length === 11 && new Set(asked).size === 11;
    const order = eleven ? asked : def.order.slice(0, 11);
    const plan = sheet.get(k + 'p') ? parsePlan(sheet.get(k + 'p')) : def.plan.map(x => Object.assign({}, x));
    return { t, def, order, plan, source: def.source || CK.basis(def), badOrder: asked.length > 0 && !eleven };
  };
  const fxToss = !custom && fx.toss ? fx.toss : null;
  const tw = sheet.get('tw') === 'a' || sheet.get('tw') === 'b' ? sheet.get('tw') : (sheet.get('tw') === 'x' || !fxToss ? '' : (fxToss.winner === a.name ? 'a' : 'b'));
  const td = sheet.get('td') === 'bowl' || sheet.get('td') === 'bat' ? sheet.get('td') : (fxToss && fxToss.decision === 'field' ? 'bowl' : 'bat');
  const batFirst = !tw ? null : (tw === 'a') === (td === 'bat') ? 'A' : 'B';
  const CO = SP.conditions || {};
  const pitch = CO.pitch && CO.pitch[sheet.get('pi')] ? sheet.get('pi') : 'normal', dew = CO.dew && CO.dew[sheet.get('dw')] ? sheet.get('dw') : 'normal';
  const conditions = {}; if (pitch !== 'normal') conditions.pitch = pitch; if (dew !== 'normal') conditions.dew = dew;
  const nightDef = !custom && !!fx.night, night = !!SP.night && (sheet.get('dn') === '1' || (sheet.get('dn') !== '0' && nightDef));
  const ov = isTest ? (sheet.get('ov') || '') : '';
  const nDef = isTest ? 4000 : 20000, nAsk = +sheet.get('n');
  return { fx: custom ? null : fx, fxAny: fx, fxGone, custom, a, b, g, venue, country, home, tw, td, batFirst, pitch, dew, conditions, night, nightDef, ov, n: Number.isInteger(nAsk) && nAsk >= 100 && nAsk <= 100000 ? nAsk : nDef, nDef, A: side('a', a), B: side('b', b) };
};
CK.sideDefault = sd => sd.order.join() === sd.def.order.slice(0, 11).join() && planStr(sd.plan) === planStr(sd.def.plan);
CK.spec = (sd, SP) => ({ name: sd.t.name, order: sd.order, plan: sd.plan.filter(x => planTotal(x) > 0), roles: rolesFor(sd.order, SP) });
CK.simOpts = s => {
  const o = { venue: s.venue, country: s.country || '_default', home: s.home, batFirst: s.batFirst, toss: s.tw ? s.td : null, conditions: Object.keys(s.conditions).length ? s.conditions : null };
  if (s.night) o.night = true;
  if (isTest) { if (s.ov === 'full') o.overs = 450; else if (/^m\d+$/.test(s.ov)) o.overs = Math.max(90, 450 - s.ov.slice(1)); else { const q = CK.fxAvail(s); if (q) o.availQ = q; } }
  return o;
};
/** one line on a fixture's weather record (schedule build): source, expected wet playing hours, mean overs left */
CK.wxLine = w => !w || w.median_overs == null ? null : `${/^forecast/.test(w.source) ? (/of/.test(w.source) ? 'Forecast + rain record' : 'Forecast') : 'Rain record'} · ${(+w.mean_wet_hours).toFixed(1)} wet h · ${Math.round(w.mean_overs)} overs`;
/** the fixture's weather-based overs available (schedule build), while the Match sheet is still at the fixture's ground */
CK.fxAvail = s => { const f = s.fx, w = f && f.weather; return w && Array.isArray(w.avail_q) && w.avail_q.length && (s.venue || null) === (f.venue || null) && (!s.country || !f.country || s.country === f.country) ? w.avail_q : null; };
/** the mean overs that this ground's weather, or the host country's, leaves of 450 */
CK.meanOvers = (s, SP) => { const q = CK.fxAvail(s) || (SP.avail_q && (SP.avail_q[s.country] || SP.avail_q._pooled)); return q && q.length ? q.reduce((t, x) => t + +x, 0) / q.length : null; };
CK.groundLabel = s => s.venue ? CK.venueName(s.venue) : s.country ? `${s.country} (no specific ground)` : 'Neutral ground, average conditions';
/** link into the Match sheet */
CK.matchHash = o => '#sheet=match&' + Object.entries(o).filter(([, v]) => v != null && v !== '').map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`).join('&');

/* ════════ in-browser simulation ════════ */
/** spec {A, B, opts, sims}; returns {job}; the job resolves to pooled raw counts (see sim.js). */
CK.simulate = async (spec, onProgress) => {
  const sp = await CK.loadSimParams();
  return { job: S.simulate({ module: '../cricket/sim-run.js', params: Object.assign({ sp, chunk: isTest ? 250 : 1000 }, spec), workers: CK.SIM_WORKERS, seed: CK.SIM_SEED, onProgress }) };
};

/* ════════ result renderers ════════ */
/** histogram + ladder + a custom line for one distribution */
CK.marketView = (el, d, o = {}) => {
  el.innerHTML = '';
  if (!d) { el.append(h('div', { class: 'sh-note', text: 'No simulated values for this market.' })); return; }
  const top = h('div'), lad = h('div'), px = h('div', { class: 'ck-px' });
  const whole = o.step === 1;   // lines at half points unless the market is priced on whole numbers
  const def = o.line != null ? o.line : Math.floor(d.quantile(0.5)) + 0.5;
  const inp = h('input', { type: 'number', step: whole ? 1 : 0.5, class: 'ck-line', value: def, 'aria-label': 'Line' });
  const drawPx = () => {
    const x = parseFloat(inp.value); if (!isFinite(x)) { px.textContent = ''; return; }
    const po = d.pOver(x), pu = d.pUnder(x), push = Math.max(0, 1 - po - pu), nv = po + pu || 1;
    px.innerHTML = `<span>Over ${S.esc(String(x))}: <b>${pc(po)}</b> · fair ${fp(po / nv)}</span><span>Under: <b>${pc(pu)}</b> · fair ${fp(pu / nv)}</span>${push > 1e-9 ? `<span>Push ${pc(push)}</span>` : ''}`;
  };
  inp.addEventListener('input', drawPx);
  S.histogram(top, { title: o.title, subtitle: `${o.when ? o.when + ' · ' : ''}mean ${F.num(d.mean, 1)} · SD ${F.num(d.sd, 1)} · median ${F.num(d.quantile(0.5), 0)}`, dist: d, markers: [{ x: d.mean, label: 'Mean' }], cumulative: 'over', xLabel: o.unit || '', height: 150, maxBars: 60 });
  const drawLadder = () => { lad.innerHTML = ''; S.ladder(lad, { dist: d, label: o.short || 'Line', odds: CK.odds.mode, lines: o.lines }); drawPx(); };
  drawLadder(); CK.odds.bind(el, drawLadder);
  el.append(top, h('div', { class: 'ck-lrow' }, h('label', { class: 'ck-lab' }, h('span', { class: 'ui-l', text: 'Your line' }), inp), px), lad);
};

/** a man's count over the simulated matches in which he bats, as his lines are settled: a bet on one who does not is void. The simulator
    puts him down for nothing in the others. bats: how many of the p.n matches count */
const whenIn = (p, key, bats) => { const o = (p[key] || []).slice(); o[0] = Math.max(0, (o[0] || 0) - (p.n - bats)); return distOf(o); };
function batRows(T, order) {
  return order.map((id, k) => {
    const p = T.players[id]; if (!p || !p.n || !p.bat1) return p && p.n ? { id, pos: k + 1, name: CK.pname(id), pbat: 0, top: 0 } : null;
    const bm = p.batm || p.bat1, d = { r1: whenIn(p, 'r1', p.bat1), rm: isTest ? whenIn(p, 'rm', bm) : null, f: whenIn(p, 'f', bm), s: whenIn(p, 's', bm) }, r = d.r1;
    return { id, pos: k + 1, name: CK.pname(id), pbat: p.bat1 / p.n, runs: r.mean, med: r.quantile(0.5), p25: r.pOver(24.5), p50: r.pOver(49.5), p100: r.pOver(99.5), top: p.top1 / p.n, balls: p.b1 / p.bat1,
             fours: d.f.mean, sixes: d.s.mean, duck: p.duck1 / p.bat1, pbatm: bm / p.n, rm: d.rm ? d.rm.mean : null, c100: p.c100 / bm, c50: p.c50 / bm, _p: p, _d: d };
  }).filter(Boolean);
}
CK.batRows = batRows;
function bowlRows(T, ids) {
  return ids.map(id => {
    const p = T.players[id]; if (!p || !p.nw) return null;
    const w = distOf(p.w1), wm = isTest ? distOf(p.wm) : null;
    return { id, name: CK.pname(id), overs: p.bb1 / p.nw / 6, wkts: w.mean, p1: w.pOver(0.5), p2: w.pOver(1.5), p3: w.pOver(2.5), p4: w.pOver(3.5), p5: w.pOver(4.5), conc: p.cr1 / p.nw, econ: p.bbm ? p.crm / p.bbm * 6 : null,
             top: p.topw1 / p.nw, wm: wm ? wm.mean : null, om: p.bbm / p.nw / 6, _p: p };
  }).filter(r => r && r.overs > 0.05).sort((x, y) => y.overs - x.overs);
}
function playerDrawer(row, kind, tshort) {
  const p = row._p, inn = isTest ? '1st innings' : 'innings', d = row._d;
  if (!p) return;
  S.drawer.open({ title: row.name, sub: `${tshort} · simulated ${kind === 'bat' ? 'batting' : 'bowling'}`, body: el => {
    if (kind === 'bat') {
      el.append(S.tiles([{ label: `Runs, ${inn}`, value: F.num(row.runs, 1), sub: 'median ' + F.num(row.med, 0) }, { label: '50+', value: pc(row.p50), sub: 'fair ' + fp(row.p50) },
        { label: '100+', value: pc(row.p100), sub: 'fair ' + fp(row.p100) }, { label: 'Top team batter', value: pc(row.top), sub: 'fair ' + fp(row.top) }]));
      el.append(h('div', { class: 'sh-note', text: `He bats in ${pc(row.pbat, 0)} of the simulated ${isTest ? 'first innings' : 'innings'}. Everything here but the top-batter price is given that he does: most books void a line on a man who does not bat.${row.pbat < 0.995 ? ` For a bet that stands either way, 50+ is ${pc(row.p50 * row.pbat)} and 100+ ${pc(row.p100 * row.pbat)}.` : ''}` }));
      const when = row.pbat < 0.995 ? 'if he bats' : '';
      CK.marketView(el.appendChild(h('div', { class: 'sh-card' })), d.r1, { title: `Runs, ${inn}`, unit: 'runs', short: 'Runs', when });
      if (isTest) CK.marketView(el.appendChild(h('div', { class: 'sh-card' })), d.rm, { title: 'Runs in the match (both innings)', unit: 'runs', short: 'Match runs', when });
      CK.marketView(el.appendChild(h('div', { class: 'sh-card' })), d.f, { title: isTest ? 'Fours in the match' : 'Fours', unit: 'fours', short: 'Fours', when });
      CK.marketView(el.appendChild(h('div', { class: 'sh-card' })), d.s, { title: isTest ? 'Sixes in the match' : 'Sixes', unit: 'sixes', short: 'Sixes', when });
      el.append(S.kv([['Balls faced (mean)', F.num(row.balls, 1)], ['Duck', pc(row.duck)]].concat(isTest ? [['Bats in the match', pc(row.pbatm)], ['A fifty in either innings', pc(row.c50)], ['A hundred in either innings', pc(row.c100)]] : []), { cols: 2 }));
    } else {
      el.append(S.tiles([{ label: `Wickets, ${inn}`, value: F.num(row.wkts, 2), sub: F.num(row.overs, 1) + ' overs' }, { label: '3+', value: pc(row.p3), sub: 'fair ' + fp(row.p3) },
        { label: '5+', value: pc(row.p5), sub: 'fair ' + fp(row.p5) }, { label: 'Top team bowler', value: pc(row.top), sub: 'fair ' + fp(row.top) }]));
      CK.marketView(el.appendChild(h('div', { class: 'sh-card' })), distOf(p.w1), { title: `Wickets, ${inn}`, unit: 'wickets', short: 'Wickets', line: 1.5 });
      if (isTest) CK.marketView(el.appendChild(h('div', { class: 'sh-card' })), distOf(p.wm), { title: 'Wickets in the match', unit: 'wickets', short: 'Match wickets', line: 3.5 });
      CK.marketView(el.appendChild(h('div', { class: 'sh-card' })), distOf(p.c1), { title: `Runs conceded, ${inn}`, unit: 'runs', short: 'Conceded' });
      el.append(S.kv([['Economy', F.num(row.econ, 2)], [`Overs, ${inn}`, F.num(row.overs, 1)]].concat(isTest ? [['Overs in the match', F.num(row.om, 1)]] : []), { cols: 2 }));
    }
  } });
}
const fairCol = (key, label, desc) => ({ key, label, fmt: 'pct:1', desc, render: v => isNum(v) ? `${F.pct(v, 1)} <span class="muted">${fp(v)}</span>` : '–', width: 104 });

/** everything shown for one simulated match. raw: pooled counts; s: match state */
CK.renderResults = (root, raw, s) => {
  const draw = () => {
    root.innerHTML = '';
    const N = raw.n, a = s.a.short, b = s.b.short, R = raw.res;
    // win chances as on the Schedule: averaged with Elo where it does so, and in an ODI with half the chance of a tie
    const price = (pA, pB, tie) => { const x = CK.blend(pA, pB, s) || { A: pA, B: pB }, t = isTest ? 0 : tie / 2; return { A: x.A + t, B: x.B + t, elo: x.elo }; };
    const W = price(R.A / N, R.B / N, R.tie / N);
    const tiles = [{ label: `${a} win`, value: pc(W.A), sub: 'fair ' + fp(W.A) }];
    if (isTest) tiles.push({ label: 'Draw', value: pc(R.draw / N), sub: 'fair ' + fp(R.draw / N) });
    tiles.push({ label: `${b} win`, value: pc(W.B), sub: 'fair ' + fp(W.B) });
    if (!isTest) tiles.push({ label: 'Tied at 50 overs', value: pc(R.tie / N, 2), sub: 'fair ' + fp(R.tie / N) });
    if (isTest) { const dec = W.A + W.B || 1; tiles.push({ label: 'Draw no bet', value: `${pc(W.A / dec)} / ${pc(W.B / dec)}`, sub: `fair ${fp(W.A / dec)} / ${fp(W.B / dec)}` }); }
    root.append(S.tiles(tiles));
    const E = D.SCH.elo, se = Math.sqrt((R.A / N) * (1 - R.A / N) / N) * (W.elo == null ? 1 : 1 - E.weight);
    if (W.elo != null) root.append(h('div', { class: 'sh-note', text: `The win chances average two forecasts on the log-odds, as the Schedule does: the simulator's (${a} ${pc(R.A / N)}, ${isTest ? `draw ${pc(R.draw / N)}, ` : ''}${b} ${pc(R.B / N)}) and a results-only Elo rating (${a} ${pc(W.elo)} of the matches with a winner; results to ${dateStr(E.as_of)}), which gets ${F.pct(E.weight, 0)} of the weight. Elo knows the sides and the country, so the XI, toss and pitch you choose move only the simulator's part. Every other market is the simulator's alone.` }));
    if (!isTest) root.append(h('div', { class: 'sh-note', text: 'A tie goes to a Super Over: half its chance is in each side\'s price.' }));
    root.append(h('div', { class: 'sh-note', text: `${F.int(N)} simulated matches at ${CK.groundLabel(s)}${s.home ? `, ${s.home === 'A' ? a : b} at home` : ', neutral'}. Simulation error of a win chance: ±${F.pct(se, 1)} (one standard error). Fair prices carry no margin.` }));
    // ---- by toss
    const fr = ['A', 'B'].map(k => { const f = raw.first[k]; return f && f.n ? { who: `${k === 'A' ? a : b} bat first`, n: f.n, pa: price(f.A / f.n, f.B / f.n, f.tie / f.n).A, pd: f.draw / f.n, pb: price(f.A / f.n, f.B / f.n, f.tie / f.n).B, inn1: distOf(f.inn1).mean } : null; }).filter(Boolean);
    const sec1 = h('div', { class: 'sh-card' }); root.append(sec1);
    sec1.append(h('div', { class: 'sh-h', text: 'By who bats first' }));
    S.table(sec1.appendChild(h('div')), [{ key: 'who', label: '' }, { key: 'n', label: 'Sims', fmt: 'int' }, fairCol('pa', `${a} win`), ...(isTest ? [fairCol('pd', 'Draw')] : []), fairCol('pb', `${b} win`),
      { key: 'inn1', label: 'First-innings total', fmt: 'num:1' }], fr);
    if (isTest) {
      const m = raw.match, dayP = [3, 4, 5].map(dn => (m.day[dn] || 0)), early = (m.day[1] || 0) + (m.day[2] || 0);
      sec1.append(S.kv([['Result inside three days', pc((early + dayP[0]) / N)], ['Innings victory', pc(m.inns_win / N)], ['Follow-on enforced', pc(m.fo / N)],
        ['Follow-on available', pc(m.fo_ok / N)], ['Overs bowled (mean)', F.num(distOf(m.overs).mean, 0)], [`${a} lead on first innings`, pc(distOf(m.lead1, 1000).pOver(0.5))]], { cols: 3 }));
    }
    // ---- markets
    const mk = [];
    const add = (label, d, o) => { if (d) mk.push(Object.assign({ label, d }, o)); };
    if (isTest) {
      add(`First-innings lead: ${a} minus ${b}`, distOf(raw.match.lead1, 1000), { unit: 'runs', short: 'Lead', step: 0.5 });
      ['A', 'B'].forEach(k => { const T = raw.teams[k], n = k === 'A' ? a : b; add(`${n} 1st-innings total`, distOf(T.t1), { unit: 'runs', short: 'Total' }); });
      ['A', 'B'].forEach(k => { const T = raw.teams[k], n = k === 'A' ? a : b; add(`${n} 2nd-innings total (when they bat again)`, distOf(T.t2), { unit: 'runs', short: 'Total' }); });
    } else {
      add('First-innings total (either side)', distOf(hmerge(raw.first.A.inn1, raw.first.B.inn1)), { unit: 'runs', short: 'Total' });
      ['A', 'B'].forEach(k => { const n = k === 'A' ? a : b; add(`${n} total, batting first`, distOf(raw.first[k].inn1), { unit: 'runs', short: 'Total' }); });
      ['A', 'B'].forEach(k => { const n = k === 'A' ? a : b; add(`${n} total, any toss (a chase stops at the target)`, distOf(raw.teams[k].t1), { unit: 'runs', short: 'Total' }); });
    }
    add('Match runs', distOf(raw.match.total), { unit: 'runs', short: 'Runs' });
    add('Match sixes', distOf(raw.match.sixes), { unit: 'sixes', short: 'Sixes' });
    add('Match fours', distOf(raw.match.fours), { unit: 'fours', short: 'Fours' });
    ['A', 'B'].forEach(k => {
      const T = raw.teams[k], n = k === 'A' ? a : b, inn = isTest ? ', 1st innings' : '';
      add(`${n} runs in the first 10 overs${inn}`, distOf(T.pp), { unit: 'runs', short: 'Runs' });
      add(`${n} score at the fall of the 1st wicket${inn}`, distOf(T.fow1), { unit: 'runs', short: 'Runs' });
      add(`${n} wickets lost${inn}`, distOf(T.w1), { unit: 'wickets', short: 'Wickets' });
      add(`${n} sixes${isTest ? ' in the match' : ''}`, distOf(T.sixes), { unit: 'sixes', short: 'Sixes' });
      add(`${n} fours${isTest ? ' in the match' : ''}`, distOf(T.fours), { unit: 'fours', short: 'Fours' });
    });
    if (isTest) add('Overs bowled in the match', distOf(raw.match.overs), { unit: 'overs', short: 'Overs' });
    else { add('Winning margin in runs (side batting first wins)', distOf(raw.match.m_runs), { unit: 'runs', short: 'Runs' }); add('Winning margin in wickets (chasing side wins)', distOf(raw.match.m_wkts), { unit: 'wickets', short: 'Wickets' }); add('Balls to spare (chasing side wins)', distOf(raw.match.m_balls), { unit: 'balls', short: 'Balls' }); }
    const sec2 = h('div', { class: 'sh-card' }), view = h('div'); root.append(sec2);
    let cur = CK._mkSel && mk.some(x => x.label === CK._mkSel) ? CK._mkSel : mk[0].label;
    const sel = S.ui.select({ label: 'Market', options: mk.map(x => ({ value: x.label, label: x.label })), value: cur, onChange: v => { CK._mkSel = cur = v; show(); } });
    const show = () => { const x = mk.find(y => y.label === cur); CK.marketView(view, x.d, { title: x.label, unit: x.unit, short: x.short, step: x.step }); };
    sec2.append(h('div', { class: 'sh-h', text: 'Totals and lines' }), sel, view); show();
    if (isTest) {
      const m = raw.match, sec3 = h('div', { class: 'sh-card' }); root.append(sec3);
      S.bar(sec3, { title: 'When the match ends', subtitle: 'share of simulated matches; days are fifths of the overs available', data: [1, 2, 3, 4, 5].map(dn => ({ label: 'Day ' + dn, value: ((m.day[dn] || 0) - (dn === 5 ? R.draw : 0)) / N })).concat([{ label: 'Draw', value: R.draw / N }]), fmt: 'pct:1', diverging: false });
    }
    // ---- players
    ['A', 'B'].forEach(k => {
      const sd = s[k], T = raw.teams[k], nme = sd.t.short, box = h('div', { class: 'sh-card' }); root.append(box);
      const inn = isTest ? '1st innings' : 'innings';
      box.append(h('div', { class: 'sh-h', text: `${sd.t.name}: batting` }));
      const bcols = [{ key: 'pos', label: '#', fmt: 'int', width: 34 }, { key: 'name', label: 'Batter', width: 150, frozen: true },
        { key: 'pbat', label: 'Bats', fmt: 'pct:0', width: 56, desc: `Chance that he bats in the ${inn}. The figures to the right, but for Top bat, are for the times he does: most books void a line on a man who does not.` },
        { key: 'runs', label: 'Runs', fmt: 'num:1', desc: `Mean runs, ${inn}, if he bats.`, bar: true }, { key: 'med', label: 'Median', fmt: 'int' },
        fairCol('p25', '25+', `Chance of 25 or more, ${inn}, if he bats, and the fair price.`), fairCol('p50', '50+', `Chance of 50 or more, ${inn}, if he bats.`), fairCol('p100', '100+', `Chance of 100 or more, ${inn}, if he bats.`),
        fairCol('top', 'Top bat', `Chance of being the side's top scorer in its ${inn} (ties split).`),
        { key: 'balls', label: 'Balls', fmt: 'num:0' }, { key: 'fours', label: '4s', fmt: 'num:1', desc: isTest ? 'Fours in the match, if he bats in it.' : 'Fours, if he bats.' }, { key: 'sixes', label: '6s', fmt: 'num:2', desc: isTest ? 'Sixes in the match, if he bats in it.' : 'Sixes, if he bats.' },
        { key: 'duck', label: 'Duck', fmt: 'pct:1', desc: `Out for nought, ${inn}, if he bats.` }];
      if (isTest) bcols.push({ key: 'rm', label: 'Match runs', fmt: 'num:1', desc: 'Mean runs over both innings, if he bats in the match.' }, fairCol('c100', '100 in match', 'A hundred in either innings, if he bats in the match.'));
      const gb = S.grid(box.appendChild(h('div')), { columns: bcols, rows: batRows(T, sd.order), height: 'auto', search: false, chips: false, footer: false, csv: `${nme}-batting.csv`, onRowClick: r => playerDrawer(r, 'bat', nme) });
      box.append(h('div', { class: 'sh-h', text: `${sd.t.name}: bowling` }));
      const wcols = [{ key: 'name', label: 'Bowler', width: 150, frozen: true }, { key: 'overs', label: 'Overs', fmt: 'num:1', desc: `Mean overs, ${inn}.` },
        { key: 'wkts', label: 'Wkts', fmt: 'num:2', desc: `Mean wickets, ${inn}.`, bar: true },
        ...(isTest ? [fairCol('p3', '3+', `P(3 or more wickets), ${inn}.`), fairCol('p5', '5+', `P(5 or more wickets), ${inn}.`)] : [fairCol('p2', '2+', 'P(2 or more wickets).'), fairCol('p3', '3+', 'P(3 or more wickets).'), fairCol('p4', '4+', 'P(4 or more wickets).')]),
        fairCol('top', 'Top bowler', `Most wickets for the side in the ${inn} (then fewest runs; ties split).`),
        { key: 'conc', label: 'Runs', fmt: 'num:1', desc: `Mean runs conceded, ${inn}.` }, { key: 'econ', label: 'Econ', fmt: 'num:2' }];
      if (isTest) wcols.push({ key: 'wm', label: 'Match wkts', fmt: 'num:2' }, { key: 'om', label: 'Match overs', fmt: 'num:1' });
      const ids = s[k === 'A' ? 'A' : 'B'].plan.map(x => x.id);
      S.grid(box.appendChild(h('div')), { columns: wcols, rows: bowlRows(T, ids), height: 'auto', search: false, chips: false, footer: false, csv: `${nme}-bowling.csv`, onRowClick: r => playerDrawer(r, 'bowl', nme) });
      void gb;
    });
    root.append(h('div', { class: 'sh-note', text: 'Click a player for his full distributions and a line pricer. Top bat and top bowler follow the usual market: the side\'s first innings.' }));
  };
  draw(); CK.odds.bind(root, draw);
};
})();
