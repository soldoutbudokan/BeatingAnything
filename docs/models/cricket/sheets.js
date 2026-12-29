/* Test / ODI workbooks: the sheets. Depends on ../../assets/sheet.js (Sheets) and app.js (window.CK). */
(function () {
'use strict';
const S = Sheets, h = S.h, F = S.fmt, CK = window.CK, D = CK.D, isTest = CK.isTest, isNum = CK.isNum, fp = CK.fp;
const get = path => r => path.split('.').reduce((o, k) => (o == null ? o : o[k]), r);
const NAME = isTest ? 'Test' : 'ODI';
let WB = null;
const phone = innerWidth < 640;
/** on a phone: the columns that answer the question first, in this order, the rest after them. widths: {key: px} */
const forPhone = (cols, first, widths) => {
  if (!phone) return cols;
  const at = c => { const i = first.indexOf(c.key); return i < 0 ? first.length : i; };
  return cols.map((c, i) => [c, i]).sort((x, y) => at(x[0]) - at(y[0]) || x[1] - y[1]).map(([c]) => Object.assign({}, c, { frozen: c.key === first[0] }, widths && widths[c.key] ? { width: widths[c.key] } : {}));
};

/* ───────── Schedule ───────── */
async function schedule(panel, sheet) {
  await CK.load();
  const fx = D.fixtures, gen = D.SCH.generated_utc;
  const eb = (fx.find(r => r.proj && r.proj.elo_blend) || {}).proj;   // win chances blended with Elo (models/intl/elo_blend.py): Tests, and ODIs with an associate side
  const since = D.SCH.since || [], age = (Date.now() - Date.parse(gen)) / 36e5;
  const more = [`Each fixture is simulated ${F.int(D.SCH.sims_per_fixture || 0)} times before the match, with the elevens named at the toss when they are out. Before that a side is given the eleven it is expected to pick: its last one if it has just played, else the men it has picked most lately, less those left out of an announced squad.`];
  if (eb) more.push(`${isTest ? 'Win chances' : 'When an associate side plays, win chances'} average the simulator's with a results-only Elo rating (results to ${CK.dateStr(eb.elo_blend.as_of)}), half each on the log-odds${isTest ? "; the draw is the simulator's" : ''}. The Match sheet shows both.`);
  if (!isTest) more.push('A tie goes to a Super Over: half its chance is in each side\'s price.');
  const priced = fx.some(r => r.market);
  if (priced) more.push('Market is what Kalshi and Polymarket quoted when this page was built; a match under way keeps the last price from before it began. The model does not use it and has not been shown to beat it.');
  if (since.length) more.push(`Played since the ball-by-ball data ended${D.T.data_to ? ` on ${CK.dateStr(D.T.data_to)}` : ''}: ${since.slice(-6).map(g => `${g.A} v ${g.B} (${g.text})`).join('; ')}${since.length > 6 ? `; and ${since.length - 6} earlier` : ''}. The results are in the Elo ratings and the elevens in the line-ups expected next; the players' own ratings wait for the deliveries.`);
  panel.append(h('p', { class: 'ck-intro', html: `Upcoming men's ${NAME}s${gen ? `, fetched ${S.esc(gen.replace('T', ' ').replace(/:\d\dZ$/, ' UTC'))}${age > 30 ? ` (${Math.round(age)} hours ago: the refresh, twice a day, is late)` : ''}` : ''}. <b>Click a row</b> to change the XI, batting order, bowling plan, toss, pitch${isTest ? ' or time available' : ' or dew'} in the Match sheet and simulate it again.` }));
  if (!fx.length) { panel.append(h('div', { class: 'sh-note', text: 'No fixtures published yet. The Match sheet works without one: pick any two sides and a ground.' })); return; }
  const prob = k => k === 'p_draw' ? r => r.proj ? r.proj.p_draw : null : r => CK.fxWin(r, k.slice(2));
  const csv = v => CK.csvPrice(v);
  const bar = r => { if (!r.proj) return ''; const p = { p_A: CK.fxWin(r, 'A'), p_B: CK.fxWin(r, 'B'), p_draw: r.proj.p_draw || 0 }, t = p.p_A + p.p_B + p.p_draw || 1; return `<span class="ck-bar3" title="${S.esc(r.A)} ${F.pct(p.p_A, 0)}${isTest ? ' · draw ' + F.pct(p.p_draw, 0) : ''} · ${S.esc(r.B)} ${F.pct(p.p_B, 0)}"><i class="a" style="width:${100 * p.p_A / t}%"></i><i class="d" style="width:${100 * p.p_draw / t}%"></i><i class="b" style="width:${100 * p.p_B / t}%"></i></span>`; };
  const STATE = { pre: 'Upcoming', in: 'In progress', over: 'Over, result to come' }, state = r => !r.modelled && CK.phase(r) === 'pre' ? 'Not modelled' : STATE[CK.phase(r)];
  const status = r => `<span class="ck-chip${CK.phase(r) === 'in' ? ' live' : state(r) === 'Upcoming' ? '' : ' off'}">${state(r)}</span>`;
  const cents = v => F.num(100 * v, Math.abs(100 * v - Math.round(100 * v)) < 0.05 ? 0 : 1);
  const quotes = r => r.market.from.map(q => `${q.name}: ${['A', 'draw', 'B'].filter(k => q[k]).map(k => `${k === 'draw' ? 'draw' : CK.short(r[k])} ${cents(q[k][0])} bid, ${cents(q[k][1])} offered`).join('; ')} (${F.int(q.volume)} ${q.unit} traded)`).concat(`Read ${r.market.at.replace('T', ' ').replace(/:\d\dZ$/, ' UTC')}`).join('\n');
  const market = (key, label, k, desc) => ({ key, label, group: 'Market', type: 'num', fmt: 'pct:1', heat: { type: 'seq', domain: [0, 1] }, desc, get: r => r.market ? r.market[k] : null, render: (v, r) => v == null ? '–' : `<span title="${S.esc(quotes(r))}">${F.pct(v, 1)}</span>` });
  const lined = r => { const m = ['A', 'B'].map(k => r.lineups[k].method), n = x => m.filter(y => y === x).length; return n('announced XI') === 2 ? 'Announced XIs' : n('announced XI') ? 'One announced XI' : n('squad') === 2 ? 'From the squads' : n('squad') ? 'One squad named' : 'Expected XIs'; };
  const cols = [
    { key: 'date', label: 'Date', type: 'text', width: 128, frozen: true, desc: 'First day (local).', render: v => S.esc(CK.dateStr(v)) },
    { key: 'match', label: 'Match', type: 'text', width: 210, frozen: true, get: r => phone ? `${CK.short(r.A)} v ${CK.short(r.B)}` : `${r.A} v ${r.B}`, desc: 'Home side first when the ground is in one side\'s country.', ...(phone ? { render: (v, r) => `${S.esc(v)} <span class="muted">${CK.dateStr(r.date).split(' ').slice(1, 3).join(' ')}</span>` } : {}) },
    { key: 'desc', label: 'Game', type: 'text', width: 96 },
    { key: 'st', label: 'Status', type: 'cat', width: 104, get: state, render: (v, r) => status(r), desc: 'By your clock. A price is made before the match and is not updated once it has begun.' },
    { key: 'pa', label: 'Side A', group: 'Model', get: prob('p_A'), fmt: 'pct:1', heat: { type: 'seq', domain: [0, 1] }, desc: `Win probability of the first-named side${isTest ? '' : ', with half the chance of a tie (a Super Over settles it)'}.` },
    ...(isTest ? [{ key: 'pd', label: 'Draw', group: 'Model', get: prob('p_draw'), fmt: 'pct:1', heat: { type: 'seq', domain: [0, 1] } }] : []),
    { key: 'pb', label: 'Side B', group: 'Model', get: prob('p_B'), fmt: 'pct:1', heat: { type: 'seq', domain: [0, 1] }, desc: 'Win probability of the second-named side.' },
    { key: 'bar', label: 'Split', group: 'Model', type: 'text', width: 112, get: r => r.proj ? r.proj.p_A : null, render: (v, r) => bar(r), filter: false, csv: () => '' },
    ...(priced ? [market('ma', 'Side A', 'p_A', 'The middle of the best bid and offer on Kalshi and Polymarket, scaled so that the results add up to 100%. Hover a price for the quotes.'),
      ...(isTest ? [market('md', 'Draw', 'p_draw')] : []), market('mb', 'Side B', 'p_B')] : []),
    { key: 'fa', label: 'Fair A', group: 'Fair price', get: prob('p_A'), fmt: v => fp(v), type: 'num', csv, desc: 'No-vig price of the first-named side (toggle American / decimal in the header).' },
    ...(isTest ? [{ key: 'fd', label: 'Fair draw', group: 'Fair price', get: prob('p_draw'), fmt: v => fp(v), type: 'num', csv }] : []),
    { key: 'fb', label: 'Fair B', group: 'Fair price', get: prob('p_B'), fmt: v => fp(v), type: 'num', csv },
    { key: 'ta', label: 'A bat first', group: 'Projected', get: r => r.proj && r.proj.A.bat_first_total, fmt: 'num:0', desc: `Mean ${isTest ? 'first-innings' : ''} total when the first-named side bats first.` },
    { key: 'tb', label: 'B bat first', group: 'Projected', get: r => r.proj && r.proj.B.bat_first_total, fmt: 'num:0' },
    ...(isTest ? [{ key: 'ov', label: 'Overs', group: 'Projected', get: r => r.proj && r.proj.overs_mean, fmt: 'num:0', desc: 'Mean overs bowled in the match.' }] : [{ key: 'six', label: 'Sixes', group: 'Projected', get: r => r.proj && r.proj.match_sixes, fmt: 'num:1' }]),
    { key: 'topa', label: 'Top bat A', group: 'Projected', type: 'text', width: 150, get: r => r.proj && r.proj.A.top_bat[0] ? `${r.proj.A.top_bat[0].name} ${F.num(r.proj.A.top_bat[0].runs, 0)}` : null, desc: 'Highest projected first-innings runs.' },
    { key: 'topb', label: 'Top bat B', group: 'Projected', type: 'text', width: 150, get: r => r.proj && r.proj.B.top_bat[0] ? `${r.proj.B.top_bat[0].name} ${F.num(r.proj.B.top_bat[0].runs, 0)}` : null },
    { key: 'ground', label: 'Ground', group: 'Fixture', type: 'text', width: 220, get: r => r.venue_name },
    { key: 'country', label: 'Host', group: 'Fixture', type: 'cat', width: 110 },
    { key: 'series', label: 'Series', group: 'Fixture', type: 'text', width: 230 },
    { key: 'xi', label: 'Lineups', group: 'Fixture', type: 'cat', width: 150, get: r => !r.modelled ? r.reason : lined(r), desc: 'Where the simulated line-ups came from: the elevens named at the toss, the announced squads (the eleven expected of them), or the sides\' last or usual elevens.' },
    ...(isTest ? [{ key: 'wx', label: 'Weather', group: 'Fixture', type: 'text', width: 250, get: r => CK.wxLine(r.weather), desc: 'What sets the time available. Within eight days of the start: the rain forecast for the ground (NOAA GFS), turned into wet playing hours by how past forecasts turned out. Further out: the ground\'s rain record for that time of year. Shows the expected wet playing hours over the five days and the mean overs the weather leaves (450 is a full match).' }] : []),
    { key: 'toss', label: 'Toss', group: 'Fixture', type: 'text', width: 170, get: r => r.toss ? `${CK.short(r.toss.winner)} won, chose to ${r.toss.decision}` : null },
  ];
  const tools = h('span', { class: 'ck-links' }, h('a', { href: CK.matchHash({}), text: 'Custom match →', onclick: e => { e.preventDefault(); WB.activate('match', { push: true, params: {} }); } }));
  const grid = sheet.grid(panel, { height: 'auto', frozen: phone ? 1 : 2, columns: forPhone(cols, ['match', 'pa', 'pd', 'pb', 'ma', 'md', 'mb', 'fa', 'fd', 'fb', 'date'], { match: 132, date: 118 }), rows: fx, sort: 'date', csv: `${CK.FMT}-schedule.csv`, footer: false, tools, searchPlaceholder: 'Search sides, grounds, series',
    rowClass: r => r.modelled ? '' : 'dim',
    onRowClick: r => { if (!r.modelled) return; WB.activate('match', { push: true, params: { fx: String(r.id) } }); } });
  CK.odds.bind(panel, () => grid.setRows(fx));
  panel.append(h('div', { class: 'ck-legend' }, h('span', null, h('i', { style: { background: 'var(--s1)' } }), 'first-named side'), isTest ? h('span', null, h('i', { style: { background: 'var(--div-mid)' } }), 'draw') : null, h('span', null, h('i', { style: { background: 'var(--s2)' } }), 'second-named side'),
    h('span', { class: 'muted', text: 'Matches in progress show the pre-match projection, not a live one. Listed but not simulated: Afghanistan, whose matches cricsheet does not carry, and sides still to be decided.' })));
  more.forEach(t => panel.append(h('p', { class: 'sh-note', text: t })));
}

/* ───────── Match (simulator) ───────── */
async function match(panel, sheet) {
  await CK.load();
  const SP = await CK.loadSimParams();
  const left = h('div', { class: 'sh-card ck-simctl' }), right = h('div', { class: 'ck-simout' });
  panel.append(h('div', { class: 'ck-simgrid' }, left, right));
  const prog = S.ui.progress(), status = h('span', { class: 'sh-note num' }), res = h('div', { class: 'sh-section', style: { gap: '14px' } });
  const down = h('button', { type: 'button', class: 'ui-btn ck-down', text: 'Change XI, toss, pitch…', onclick: () => left.scrollIntoView({ block: 'start', behavior: 'smooth' }) });   // phones: the settings come after the prices
  right.append(h('div', { class: 'ck-progrow' }, prog, status, down), res);
  let job = null, last = null, stale = false, runTok = 0;
  const st = () => CK.matchState(sheet, SP);
  const CLEAR = { ao: null, ap: null, bo: null, bp: null };
  const markStale = () => { if (last && !stale) { stale = true; status.textContent = 'Settings changed: these are the old prices. Run again to update.'; res.classList.add('ck-stale'); } };
  const rated = id => !!(SP.batters[id] || SP.bowlers[id]);

  function drawControls() {
    const s = st(); left.innerHTML = '';
    const set = (o, re = true) => { sheet.set(o); markStale(); if (re) drawControls(); };
    if (s.fx) {
      const f = s.fx;
      left.append(h('div', { class: 'ck-fx' }, h('div', { class: 't', text: `${f.A} v ${f.B}` }), h('div', { class: 'sh-note', text: `${f.desc} · ${f.series}` }),
        h('div', { class: 'sh-note', text: `${CK.dateStr(f.date)} · ${f.venue_name}${{ pre: '', in: ' · in progress (this is the pre-match view)', over: ' · over (this is the pre-match view)' }[CK.phase(f)]}` }),
        ...(isTest && CK.wxLine(f.weather) ? [h('div', { class: 'sh-note', text: `Weather · ${CK.wxLine(f.weather)}` })] : [])));
    } else if (s.fxAny && !s.fxAny.modelled) left.append(h('div', { class: 'sh-note warn', text: `${s.fxAny.A} v ${s.fxAny.B} cannot be simulated: ${s.fxAny.reason}. Showing a custom match instead.` }));
    else if (s.fxGone) left.append(h('div', { class: 'sh-note warn', text: `The fixture in this link is no longer in the schedule. Showing ${s.a.name} v ${s.b.name} as a custom match instead.` }));
    const topts = D.teams.map(t => ({ value: t.short, label: `${t.short} · ${t.name}` }));
    const pick = (k, v) => { const o = Object.assign({ fx: null, g: null, tw: null, td: null }, CLEAR); o.a = k === 'a' ? v : (v === s.a.short ? s.b.short : s.a.short); o.b = k === 'b' ? v : (v === s.b.short ? s.a.short : s.b.short); set(o); };
    const sa = S.ui.select({ label: 'Side A', options: topts, value: s.a.short, onChange: v => pick('a', v) });
    const sb = S.ui.select({ label: 'Side B', options: topts, value: s.b.short, onChange: v => pick('b', v) });
    // grounds: fixture / home countries first, then every ground by country
    const gopts = [];
    const seen = new Set(), push = (value, label) => { if (!seen.has(value)) { seen.add(value); gopts.push({ value, label }); } };
    if (s.fx) push(s.fx.venue ? 'v:' + s.fx.venue : (s.fx.env_known ? 'c:' + s.fx.country : 'n'), `Fixture ground · ${s.fx.venue_name}`);
    [s.a, s.b].forEach(t => { if (SP.env[t.name]) push('c:' + t.name, `In ${t.name} (no specific ground)`); });
    push('n', 'Neutral ground, average conditions');
    D.venues.filter(v => SP.venues[v.venue]).sort((x, y) => x.country.localeCompare(y.country) || y.matches - x.matches).forEach(v => push('v:' + v.venue, `${v.country} · ${v.name}`));
    Object.keys(SP.env).filter(c => c !== '_default').sort().forEach(c => push('c:' + c, `In ${c} (no specific ground)`));
    const gsel = S.ui.select({ label: 'Ground', options: gopts, value: s.g, onChange: v => set({ g: v }) });
    const tw = S.ui.select({ label: 'Toss won by', options: [{ value: '', label: 'Unknown (half each way)' }, { value: 'a', label: s.a.short }, { value: 'b', label: s.b.short }], value: s.tw, onChange: v => set({ tw: v || 'x' }) });
    const td = S.ui.segmented({ label: 'Chooses to', options: [{ value: 'bat', label: 'Bat' }, { value: 'bowl', label: 'Bowl' }], value: s.td, onChange: v => set({ td: v }, false) });
    const CO = SP.conditions || {}, lab = { normal: 'Normal for the ground', flat: 'Flat (a road)', green: 'Green seamer', turning: 'Dry, turning', tough: 'Hard to bat on', none: 'None', heavy: 'Heavy' };
    const pi = CO.pitch ? S.ui.select({ label: 'Pitch', options: ['normal', 'flat', 'green', 'turning', 'tough'].filter(k => CO.pitch[k]).map(k => ({ value: k, label: lab[k] })), value: s.pitch, onChange: v => set({ pi: v === 'normal' ? null : v }, false) }) : null;
    const dw = CO.dew ? S.ui.select({ label: 'Dew (second innings)', options: ['none', 'normal', 'heavy'].filter(k => CO.dew[k]).map(k => ({ value: k, label: k === 'normal' ? 'Normal' : lab[k] })), value: s.dew, onChange: v => set({ dw: v === 'normal' ? null : v }, false) }) : null;
    const left450 = isTest ? CK.meanOvers(s, SP) : null, about = left450 ? ` (about ${F.num(left450, 0)} overs)` : '';
    const ov = isTest ? S.ui.select({ label: 'Time available', options: [{ value: '', label: (CK.fxAvail(s) ? 'From the weather at the ground' : 'As usual in the host country') + about }, { value: 'full', label: 'No time lost (450 overs)' }, { value: 'm45', label: 'Half a day lost (405 overs)' }, { value: 'm90', label: 'A day lost (360 overs)' }, { value: 'm180', label: 'Two days lost (270 overs)' }], value: s.ov, onChange: v => set({ ov: v || null }, false) }) : null;
    const dn = SP.night ? S.ui.segmented({ label: 'Hours', options: [{ value: '0', label: 'Day' }, { value: '1', label: 'Day-night' }], value: s.night ? '1' : '0', onChange: v => set({ dn: (v === '1') === s.nightDef ? null : v }, false) }) : null;
    const nopts = isTest ? [2000, 4000, 10000, 20000] : [5000, 10000, 20000, 50000];
    const sims = S.ui.select({ label: 'Simulations', options: nopts.map(v => ({ value: v, label: F.int(v) })), value: s.n, onChange: v => set({ n: v === s.nDef ? null : v }, false) });
    const run = S.ui.button({ label: 'Run simulation', primary: true, onClick: () => go(true) });
    run.classList.add('ck-run');
    const reset = S.ui.button({ label: 'Reset', onClick: () => { sheet.set(Object.assign({ g: null, tw: null, td: null, n: null, pi: null, dw: null, dn: null, ov: null }, CLEAR)); markStale(); drawControls(); } });
    const eA = CK.checkPlan(s.A.plan, s.A.order, !!SP.captain).errs, eB = CK.checkPlan(s.B.plan, s.B.order, !!SP.captain).errs;
    if (eA.length || eB.length) run.disabled = true;
    left.append(S.ui.row(sa, sb), gsel, S.ui.row(tw, s.tw ? td : h('span')), S.ui.row(pi || h('span'), dw || ov || h('span')), ...(dn ? [dn] : []), S.ui.row(sims, run, reset));
    left.append(h('div', { class: 'sh-note', text: `${s.home ? (s.home === 'A' ? s.a.short : s.b.short) + ' are at home' : 'Neutral ground: no home advantage'}${s.batFirst ? `; ${s.batFirst === 'A' ? s.a.short : s.b.short} bat first` : ''}. ${SP.toss && s.tw ? 'The captain has seen the pitch, so his choice counts: sides that are put in make fewer runs than sides that chose to bat. ' : ''}${isTest && CK.fxAvail(s) && !s.ov ? 'Time available comes from the weather at the ground (forecast when near, rain record otherwise; Method). Pitch is a scenario dial sized from the data, not a forecast for this match.' : `Pitch${isTest ? ' and time' : ' and dew'} are scenario dials sized from the data (Method), not forecasts for this match.`}` }));
    if (eA.length || eB.length) left.append(h('div', { class: 'sh-note bad', text: 'Fix the bowling plan before running: ' + [...eA.map(e => s.a.short + ': ' + e), ...eB.map(e => s.b.short + ': ' + e)].join('; ') + '.' }));
    left.append(sideEditor(s, 'a'), sideEditor(s, 'b'));
    left.append(h('div', { class: 'sh-note', text: `Seed ${CK.SIM_SEED}, ${CK.SIM_WORKERS} workers: the same link reproduces the same numbers. A player marked * has no rating in this format and uses the prior for his role plus his side's team term.` }));
  }

  const CAPTAIN_NOTE = 'The simulated captain starts from these and chooses over by over: a man who is taking wickets stays on, a costly one comes off sooner.';
  function sideEditor(s, k) {
    const sd = k === 'a' ? s.A : s.B, t = sd.t, box = h('div', { class: 'ck-roster' });
    const put = o => {
      const x = {};
      if (o.order) x[k + 'o'] = o.order.join() === sd.def.order.slice(0, 11).join() ? null : o.order.join(',');
      if (o.plan) x[k + 'p'] = CK.planStr(o.plan) === CK.planStr(sd.def.plan) ? null : CK.planStr(o.plan);
      sheet.set(x); markStale(); drawControls();
    };
    box.append(h('div', { class: 'ck-rhead' }, h('div', { class: 'sh-h', text: `${t.name} XI` }), CK.sideDefault(sd) ? h('span', { class: 'sh-note', text: 'default' }) : S.ui.button({ label: 'Reset ' + t.short, onClick: () => { sheet.set({ [k + 'o']: null, [k + 'p']: null }); markStale(); drawControls(); } })));
    box.append(h('div', { class: 'sh-note', text: 'Default: ' + sd.source + '.' }));
    const ch = sd.def.changes || [], alt = sd.def.alternates || [];
    if (ch.length) box.append(h('div', { class: 'sh-note', text: ch.map(c => `${c.in_name} for ${c.out_name}${c.why ? ` (${c.why})` : ''}`).join('; ') + '.' }));
    if (alt.length) box.append(h('div', { class: 'sh-note', text: `In doubt: ${alt.map(c => `${c.in_name} may play for ${c.out_name} (${F.pct(c.weight, 0)})`).join('; ')}. The Schedule's price averages over both elevens; this sheet simulates the one below.` }));
    if (sd.badOrder) box.append(h('div', { class: 'sh-note warn', text: 'The batting order in this link is not eleven different men, so the default eleven is shown.' }));
    const blab = id => { const p = CK.player(id); return p && p.bat ? `avg ${F.num(p.bat.all.avg, 1)} · SR ${F.num(p.bat.all.sr, 0)}` : 'no batting record'; };
    if (SP.next) box.append(h('div', { class: 'sh-note', text: `The openers walk out as listed. After that the list says who is due, and the simulated side goes by the moment as sides do: a hitter earlier in the last overs, a steadier man after early wickets${isTest ? ', a bowler to see out the day' : ''}.` }));
    box.append(S.ui.dragList({ label: 'Batting order (drag, or focus and Alt+↑/↓)', items: sd.order.map(id => ({ id, label: CK.pname(id) + (rated(id) ? '' : ' *'), sub: blab(id) })), onChange: ids => put({ order: ids }) }));
    // swap a player
    const outSel = S.ui.select({ label: 'Take out', options: sd.order.map(id => ({ value: id, label: CK.pname(id) })), value: sd.order[sd.order.length - 1] });
    const bench = (t.squad || []).filter(x => !sd.order.includes(x.id)).sort((x, y) => String(y.last_app).localeCompare(String(x.last_app)) || y.apps - x.apps), sq = bench.map(x => x.id);
    const seen1 = x => Date.parse(t.last_match) - Date.parse(x.last_app) > 365 * 864e5 ? `last picked ${CK.dateStr(x.last_app).split(' ').slice(2).join(' ')}` : 'squad';   // some of these have retired
    const mine = D.players.filter(p => p.team === t.name && !sd.order.includes(p.id) && !sq.includes(p.id)).map(p => p.id);
    const other = D.players.filter(p => p.team !== t.name && !sd.order.includes(p.id)).sort((x, y) => String(x.team).localeCompare(String(y.team)) || x.name.localeCompare(y.name)).map(p => p.id);
    const plab = id => { const p = CK.player(id); if (!p) return CK.pname(id); const bits = []; if (p.bat) bits.push('bat ' + F.num(p.bat.all.avg, 0)); if (p.bowl) bits.push('bowl ' + F.num(p.bowl.all.avg, 0)); return `${p.name} · ${bits.join(' / ')}`; };
    const inSel = S.ui.select({ label: 'Bring in (latest picks first, then anyone)', options: bench.map(x => ({ value: x.id, label: `${plab(x.id)} · ${seen1(x)}` })).concat(mine.map(id => ({ value: id, label: plab(id) })), other.map(id => ({ value: id, label: `${plab(id)} · ${CK.short(CK.player(id).team)}` }))), value: sq[0] || mine[0] || other[0] });
    const swap = S.ui.button({ label: 'Swap', onClick: () => {
      const o = outSel.value, n = inSel.value; if (!o || !n) return;
      const order = sd.order.map(id => id === o ? n : id);
      let plan = sd.plan.map(x => Object.assign({}, x));
      const had = plan.find(x => x.id === o), pn = CK.player(n), sqn = (t.squad || []).find(x => x.id === n);
      // one bowler for another takes his overs, spread over the phases as he bowls them; anyone else bowls what he usually does
      if (had && CK.bowls(o) && CK.bowls(n)) Object.assign(had, { id: n }, CK.takeOver(had, o, n));
      else {
        plan = plan.filter(x => x.id !== o);
        const use = (sqn && sqn.usage) || (pn && pn.usage), f = CK.groundFactor(n, { country: s.country, home: s.home === (k === 'a' ? 'A' : 'B') });
        if (use && (isTest ? Math.max(...use) >= 0.01 : use[0] + use[1] + use[2] >= 0.3) && !plan.some(x => x.id === n)) { const r = { id: n }; CK.PH.forEach((q, i) => { r[q] = isTest ? +(100 * use[i] * f[i]).toFixed(1) : SP.captain ? +use[i].toFixed(1) : Math.round(use[i]); }); if (CK.PH.some(q => r[q] > 0)) plan.push(r); }
      }
      put({ order, plan });
    } });
    box.append(h('div', { class: 'ck-swap' }, outSel, inSel, swap));
    // bowling plan
    const byUsual = !isTest && !!SP.captain;   // usual overs, to a tenth, that the simulated captain starts from
    const ck = CK.checkPlan(sd.plan, sd.order, !!SP.captain);
    const tb = h('table', { class: 'sh-tbl ck-ptab' });
    tb.append(h('thead', null, h('tr', null, h('th', { text: 'Bowler' }), ...(isTest ? ['New', 'Mid', 'Old'] : ['PP', 'Mid', 'Death']).map((x, i) => h('th', { class: 'n', text: x, title: `${CK.PH_LABEL[i]}: ${CK.PH_HINT[i].toLowerCase()}` })), h('th', { class: 'n', text: 'Avg', title: 'True bowling average (lower is better)' }))));
    const bd = h('tbody'); tb.append(bd);
    const tot = x => CK.PH.reduce((a, q) => a + (+x[q] || 0), 0);
    const cand = sd.order.filter(id => sd.plan.some(x => x.id === id) || (CK.player(id) && CK.player(id).bowl));
    cand.sort((x, y) => tot(sd.plan.find(z => z.id === y) || {}) - tot(sd.plan.find(z => z.id === x) || {}));
    cand.forEach(id => {
      const row = sd.plan.find(x => x.id === id) || { id }, p = CK.player(id);
      const tr = h('tr', null, h('td', { class: 'ck-pn', text: CK.pname(id) + (p && p.bowl_type ? ' · ' + p.bowl_type : '') }));
      CK.PH.forEach((q, i) => {
        const inp = h('input', { type: 'number', min: 0, max: isTest ? 100 : CK.PH_MAX[i], step: byUsual ? 'any' : 1, class: 'ck-ov', value: +(row[q] || 0), 'aria-label': `${CK.pname(id)} ${CK.PH_LABEL[i]}` });
        inp.addEventListener('change', () => { let v = Math.max(0, +inp.value || 0); v = isTest ? Math.min(100, +v.toFixed(1)) : Math.min(CK.PH_MAX[i], byUsual ? +v.toFixed(1) : Math.round(v)); const plan = sd.plan.map(x => Object.assign({}, x)); let r = plan.find(x => x.id === id); if (!r) { r = { id }; CK.PH.forEach(z => { r[z] = 0; }); plan.push(r); } r[q] = v; put({ plan }); });
        tr.append(h('td', { class: 'n' }, inp));
      });
      tr.append(h('td', { class: 'n muted', text: p && p.bowl ? F.num(p.bowl.all.avg, 1) : '–' }));
      bd.append(tr);
    });
    bd.append(h('tr', { class: 'ck-tot' }, h('td', { text: isTest ? 'Total' : byUsual ? 'Total (scaled to 10 / 30 / 10)' : 'Total (need 10 / 30 / 10)' }), ...ck.tot.map((v, i) => h('td', { class: 'n' + (!isTest && !byUsual && v !== [10, 30, 10][i] ? ' bad' : ''), text: isTest ? F.num(v, 0) + '%' : byUsual ? F.num(v, 1) : String(v) })), h('td')));
    if (!isTest && !byUsual && ck.errs.length) {
      // top up or trim each phase to 10 / 30 / 10 within the 10-over cap, favouring whoever already bowls most in it
      const fill = () => {
        const P = sd.plan.filter(x => sd.order.includes(x.id)).map(x => Object.assign({}, x));
        sd.order.forEach(id => { const p = CK.player(id); if (!P.some(x => x.id === id) && p && p.bowl && p.bowl.role && !/part/.test(p.bowl.role)) P.push({ id, pp: 0, mid: 0, death: 0 }); });
        CK.PH.forEach((q, i) => {
          let t = P.reduce((a, x) => a + (+x[q] || 0), 0), guard = 0;
          while (t !== [10, 30, 10][i] && guard++ < 300) {
            if (t < [10, 30, 10][i]) { const c = P.filter(x => tot(x) < 10 && (x[q] || 0) < CK.PH_MAX[i]).sort((x, y) => (y[q] || 0) - (x[q] || 0) || tot(x) - tot(y))[0]; if (!c) break; c[q] = (c[q] || 0) + 1; t++; }
            else { const c = P.filter(x => (x[q] || 0) > 0).sort((x, y) => (x[q] || 0) - (y[q] || 0))[0]; if (!c) break; c[q]--; t--; }
          }
        });
        put({ plan: P });
      };
      box.append(h('div', { class: 'ck-rhead' }, h('span', { class: 'sh-note bad', text: 'The overs no longer add up.' }), S.ui.button({ label: 'Fill the overs', onClick: fill })));
    }
    box.append(h('div', { class: 'ui-l', text: 'Bowling plan' }), h('div', { class: 'sh-note', text: isTest ? 'Share (%) of the side\'s overs while the ball is new (its first 20 overs), in the middle (21–55) and old (56–80). Each column is rescaled to 100%. ' + (SP.captain ? CAPTAIN_NOTE : 'Spells are drawn from these shares, so no two simulated innings are bowled the same way.') : byUsual ? 'Usual overs in the powerplay (1–10), the middle (11–40) and at the death (41–50). Each column is rescaled to 10, 30 and 10 overs. ' + CAPTAIN_NOTE + ' At most 10 a bowler.' : 'Whole overs per phase: powerplay (1–10), middle (11–40), death (41–50). At most 10 a bowler.' }), h('div', { class: 'sh-tbl-wrap' }, tb));
    return box;
  }
  function go(fromUser) {
    if (job) job.cancel();
    const tok = ++runTok, s = st();
    if (CK.checkPlan(s.A.plan, s.A.order, !!SP.captain).errs.length || CK.checkPlan(s.B.plan, s.B.order, !!SP.captain).errs.length) { status.textContent = 'Fix the bowling plan first.'; return; }
    const params = { A: CK.spec(s.A, SP), B: CK.spec(s.B, SP), opts: CK.simOpts(s), sims: s.n };
    prog.set(0); status.textContent = `Running ${F.int(s.n)} matches…`; stale = false; if (last) res.classList.add('ck-stale');
    const t0 = performance.now();
    CK.simulate(params, f => { if (tok === runTok) prog.set(f); }).then(w => { if (tok !== runTok) { w.job.cancel(); const e = new Error('superseded'); e.cancelled = true; throw e; } job = w.job; return w.job.promise; }).then(raw => {
      if (tok !== runTok) return;
      job = null; prog.set(1); last = { s, raw };
      status.textContent = `${F.int(raw.n)} matches in ${F.num((performance.now() - t0) / 1000, 1)} s.`;
      CK.simLast = { raw, params, state: s };
      CK.renderResults(res, raw, s); res.classList.remove('ck-stale');
      if (fromUser === true && innerWidth < 1000) right.scrollIntoView({ block: 'start', behavior: 'smooth' });
    }).catch(e => { job = null; if (e && e.cancelled) return; status.textContent = ''; res.innerHTML = ''; res.append(S.errorEl(e, 'Simulation failed')); });
  }
  drawControls();
  sheet.onState(() => { drawControls(); go(); });
  go();
}

/* ───────── Batters / Bowlers ───────── */
const phaseShort = isTest ? ['New', 'Mid', 'Old'] : ['PP', 'Mid', 'Death'];
function batCols() {
  const a = k => (D.P.avg_bat && D.P.avg_bat[k]) || {};
  const main = isTest ? 'avg' : 'sr';
  return [
    { key: 'name', label: 'Batter', type: 'text', width: 170, frozen: true },
    { key: 'team', label: 'Side', type: 'cat', width: 64, frozen: true, get: r => CK.short(r.team) },
    { key: 'role', label: 'Role', type: 'cat', width: 104, get: r => r.bat && CK.ROLE[r.bat.role], desc: 'From his mean batting position over his last ten innings.' },
    { key: 'hand', label: 'Hand', type: 'cat', width: 56, get: r => r.bat_hand },
    { key: 'age', label: 'Age', fmt: 'num:1', width: 56 },
    { key: 'avg', label: 'True avg', group: 'Rating', get: get('bat.all.avg'), fmt: 'num:1', heat: { center: a('all').avg ?? 30 }, desc: 'Runs per dismissal against the reference deliveries (recent matches between full members), with the real opponents, grounds and match states. Shrunk toward players like him.' },
    { key: 'sr', label: 'True SR', group: 'Rating', get: get('bat.all.sr'), fmt: 'num:1', heat: { center: a('all').sr ?? 60 }, desc: 'Runs per 100 balls on the same deliveries.' },
    { key: 'bpd', label: 'Balls/out', group: 'Rating', get: r => r.bat ? 100 / r.bat.all.out_pct : null, fmt: 'num:0', desc: 'Balls faced per dismissal.' },
    { key: 'rv', label: 'Value/100b', group: 'Rating', get: get('bat.vs_avg.all.rv100'), fmt: 'signed:1', heat: { center: 0 }, desc: `Runs added per 100 balls against the average batter on the same deliveries. A dismissal costs ${isTest ? 'the reference runs per wicket' : 'the runs a wicket is worth at that point of an innings'}.` },
    { key: 'sd', label: '± avg', group: 'Rating', get: get('bat.sd.avg'), fmt: 'num:1', desc: 'Posterior SD of the true average from his own coefficients (somewhat too small: it ignores the other terms).' },
    { key: 'pace', label: isTest ? 'Avg v pace' : 'SR v pace', group: 'Splits', get: get('bat.pace.' + main), fmt: 'num:1', heat: { center: a('pace')[main] } },
    { key: 'spin', label: isTest ? 'Avg v spin' : 'SR v spin', group: 'Splits', get: get('bat.spin.' + main), fmt: 'num:1', heat: { center: a('spin')[main] } },
    { key: 'home', label: 'Avg home', group: 'Splits', get: get('bat.home.avg'), fmt: 'num:1', heat: { center: a('home').avg } },
    { key: 'away', label: 'Avg away', group: 'Splits', get: get('bat.away.avg'), fmt: 'num:1', heat: { center: a('away').avg }, desc: 'Away includes neutral grounds.' },
    ...[0, 1, 2].map(i => ({ key: 'p' + i, label: `${isTest ? 'Avg' : 'SR'} ${phaseShort[i]}`, group: 'Phases', get: get(`bat.p${i}.${main}`), fmt: 'num:1', heat: { center: a('p' + i)[main] }, desc: `${D.P.phase_labels[i]}: every reference delivery of that phase.` })),
    ...CK.TYPES.map(([k, l]) => ({ key: 't_' + k, label: l, group: 'By bowling type', get: get(`bat.by_type.${k}.d_avg`), fmt: 'signed:1', heat: { center: 0 }, desc: `True average against ${l.toLowerCase()} minus the average batter's on the same deliveries.` })),
    { key: 'c_inns', label: 'Inns', group: 'Career', get: get('bat.career.inns'), fmt: 'int' },
    { key: 'c_runs', label: 'Runs', group: 'Career', get: get('bat.career.runs'), fmt: 'int' },
    { key: 'c_avg', label: 'Avg', group: 'Career', get: get('bat.career.avg'), fmt: 'num:1' },
    { key: 'c_sr', label: 'SR', group: 'Career', get: get('bat.career.sr'), fmt: 'num:1' },
    { key: 'c_hs', label: 'HS', group: 'Career', get: get('bat.career.hs'), fmt: 'int' },
    { key: 'c_100', label: '100s', group: 'Career', get: get('bat.career.hundreds'), fmt: 'int' },
    { key: 'r_inns', label: 'Inns', group: 'Recent', get: get('bat.recent.inns'), fmt: 'int', desc: `Since ${D.P.pool_since}.` },
    { key: 'r_avg', label: 'Avg', group: 'Recent', get: get('bat.recent.avg'), fmt: 'num:1' },
    { key: 'r_sr', label: 'SR', group: 'Recent', get: get('bat.recent.sr'), fmt: 'num:1' },
    { key: 'last', label: 'Last played', group: 'Recent', type: 'text', width: 96, get: r => r.last_played },
  ];
}
function bowlCols() {
  const a = k => (D.P.avg_bowl && D.P.avg_bowl[k]) || {};
  return [
    { key: 'name', label: 'Bowler', type: 'text', width: 170, frozen: true },
    { key: 'team', label: 'Side', type: 'cat', width: 64, frozen: true, get: r => CK.short(r.team) },
    { key: 'type', label: 'Type', type: 'cat', width: 64, get: r => r.bowl_type || (r.bowl_group ? r.bowl_group + '?' : null), desc: 'A trailing ? means pace / spin was inferred from how his deliveries behave.' },
    { key: 'role', label: 'Role', type: 'cat', width: 120, get: r => r.bowl && CK.BROLE[r.bowl.role] },
    { key: 'age', label: 'Age', fmt: 'num:1', width: 56 },
    { key: 'avg', label: 'True avg', group: 'Rating', get: get('bowl.all.avg'), fmt: 'num:1', heat: { center: a('all').avg ?? 32, reverse: true }, desc: 'Runs conceded per wicket against the reference deliveries, in his own mix of phases. Lower is better.' },
    { key: 'econ', label: 'True econ', group: 'Rating', get: get('bowl.all.econ'), fmt: 'num:2', heat: { center: a('all').econ ?? 4, reverse: true } },
    { key: 'sr', label: 'Balls/wkt', group: 'Rating', get: get('bowl.all.sr'), fmt: 'num:0', heat: { center: a('all').sr ?? 60, reverse: true } },
    { key: 'rv', label: 'Value/over', group: 'Rating', get: r => r.bowl ? -r.bowl.vs_avg.all.rv_over : null, fmt: 'signed:2', heat: { center: 0 }, desc: 'Runs saved per over against the average bowler on the same deliveries, wickets valued in runs. Higher is better.' },
    { key: 'sd', label: '± avg', group: 'Rating', get: get('bowl.sd.avg'), fmt: 'num:1' },
    { key: 'rhb', label: 'Avg v RHB', group: 'Splits', get: get('bowl.rhb.avg'), fmt: 'num:1', heat: { center: a('rhb').avg, reverse: true } },
    { key: 'lhb', label: 'Avg v LHB', group: 'Splits', get: get('bowl.lhb.avg'), fmt: 'num:1', heat: { center: a('lhb').avg, reverse: true } },
    { key: 'home', label: 'Avg home', group: 'Splits', get: get('bowl.home.avg'), fmt: 'num:1', heat: { center: a('home').avg, reverse: true } },
    { key: 'away', label: 'Avg away', group: 'Splits', get: get('bowl.away.avg'), fmt: 'num:1', heat: { center: a('away').avg, reverse: true } },
    ...[0, 1, 2].map(i => ({ key: 'p' + i, label: `${isTest ? 'Avg' : 'Econ'} ${phaseShort[i]}`, group: 'Phases', get: get(`bowl.p${i}.${isTest ? 'avg' : 'econ'}`), fmt: isTest ? 'num:1' : 'num:2', heat: { center: a('p' + i)[isTest ? 'avg' : 'econ'], reverse: true }, desc: D.P.phase_labels[i] })),
    ...[0, 1, 2].map(i => ({ key: 'mx' + i, label: phaseShort[i] + ' %', group: 'Usage', get: r => r.bowl && r.bowl.phase_mix ? r.bowl.phase_mix[i] : null, fmt: 'pct:0', heat: { type: 'seq', domain: [0, 1] }, desc: 'Share of his recency-weighted balls bowled in the phase.' })),
    { key: 'opm', label: 'Overs/match', group: 'Usage', get: get('bowl.overs_per_match'), fmt: 'num:1' },
    { key: 'c_m', label: 'Matches', group: 'Career', get: get('bowl.career.matches'), fmt: 'int' },
    { key: 'c_w', label: 'Wkts', group: 'Career', get: get('bowl.career.wkts'), fmt: 'int' },
    { key: 'c_avg', label: 'Avg', group: 'Career', get: get('bowl.career.avg'), fmt: 'num:1' },
    { key: 'c_econ', label: 'Econ', group: 'Career', get: get('bowl.career.econ'), fmt: 'num:2' },
    { key: 'r_w', label: 'Wkts', group: 'Recent', get: get('bowl.recent.wkts'), fmt: 'int', desc: `Since ${D.P.pool_since}.` },
    { key: 'r_avg', label: 'Avg', group: 'Recent', get: get('bowl.recent.avg'), fmt: 'num:1' },
    { key: 'last', label: 'Last played', group: 'Recent', type: 'text', width: 96, get: r => r.last_played },
  ];
}
function splitTable(el, blk, rows, cols) {
  S.table(el, [{ key: 'l', label: '' }].concat(cols.map(([k, l, f]) => ({ key: k, label: l, fmt: f }))), rows.filter(([k]) => blk[k]).map(([k, l]) => Object.assign({ l }, blk[k])));
}
function openBatter(p, grid) {
  S.drawer.open({ title: p.name, sub: [p.team, p.bat.role && CK.ROLE[p.bat.role], p.bat_hand && (p.bat_hand === 'L' ? 'left-hand bat' : 'right-hand bat'), p.age && 'age ' + F.num(p.age, 0)].filter(Boolean).join(' · '),
    nav: grid ? { prev: () => grid.step(-1), next: () => grid.step(1) } : null, keepScroll: true, body: el => {
      const b = p.bat;
      el.append(S.tiles([{ label: 'True average', value: F.num(b.all.avg, 1), sub: '± ' + F.num(b.sd.avg, 1) }, { label: 'True strike rate', value: F.num(b.all.sr, 1), sub: '± ' + F.num(b.sd.sr, 1) },
        { label: 'Value per 100 balls', value: F.signed(b.vs_avg.all.rv100, 1), sub: 'v average batter' }, { label: 'Balls per dismissal', value: F.num(100 / b.all.out_pct, 0) }]));
      const C = [['avg', 'Avg', 'num:1'], ['sr', 'SR', 'num:1'], ['bnd_pct', 'Boundary %', 'num:1'], ['dot_pct', 'Dot %', 'num:1']];
      el.append(h('div', { class: 'ck-sub', text: 'Splits (true rates on the reference deliveries)' }));
      splitTable(el.appendChild(h('div')), b, [['all', 'All (his own phase mix)'], ['pace', 'v pace'], ['spin', 'v spin'], ['home', 'At home'], ['away', 'Away / neutral'], ['p0', D.P.phase_labels[0]], ['p1', D.P.phase_labels[1]], ['p2', D.P.phase_labels[2]]], C);
      const bt = CK.TYPES.filter(([k]) => b.by_type && b.by_type[k]).map(([k, l]) => ({ label: l, value: b.by_type[k].d_avg, desc: `avg ${F.num(b.by_type[k].avg, 1)}, SR ${F.num(b.by_type[k].sr, 1)}` }));
      if (bt.length) S.bar(el.appendChild(h('div')), { title: 'Average v each bowling type, against the average batter', data: bt, center: 0, fmt: 'signed:1' });
      const kv = [];
      if (b.career) kv.push(['Career', `${F.int(b.career.runs)} runs @ ${F.num(b.career.avg, 1)}, SR ${F.num(b.career.sr, 1)}, ${b.career.inns} inns, HS ${b.career.hs}, ${b.career.hundreds} hundreds`]);
      if (b.recent) kv.push([`Since ${D.P.pool_since}`, `${F.int(b.recent.runs)} runs @ ${F.num(b.recent.avg, 1)}, SR ${F.num(b.recent.sr, 1)}, ${b.recent.inns} inns`]);
      kv.push(['Last played', p.last_played || '–']);
      if (b.inactive_factor < 0.999) kv.push(['Inactivity', `individual rating kept at ${F.pct(b.inactive_factor, 0)}; the rest reverts to players like him`]);
      el.append(S.kv(kv));
    } });
}
function openBowler(p, grid) {
  S.drawer.open({ title: p.name, sub: [p.team, p.bowl.role && CK.BROLE[p.bowl.role], p.bowl_type, p.age && 'age ' + F.num(p.age, 0)].filter(Boolean).join(' · '),
    nav: grid ? { prev: () => grid.step(-1), next: () => grid.step(1) } : null, keepScroll: true, body: el => {
      const b = p.bowl;
      el.append(S.tiles([{ label: 'True average', value: F.num(b.all.avg, 1), sub: '± ' + F.num(b.sd.avg, 1) }, { label: 'True economy', value: F.num(b.all.econ, 2), sub: '± ' + F.num(b.sd.econ, 2) },
        { label: 'Balls per wicket', value: F.num(b.all.sr, 0) }, { label: 'Value per over', value: F.signed(-b.vs_avg.all.rv_over, 2), sub: 'runs saved v average' }]));
      const C = [['avg', 'Avg', 'num:1'], ['econ', 'Econ', 'num:2'], ['sr', 'Balls/wkt', 'num:0'], ['dot_pct', 'Dot %', 'num:1']];
      el.append(h('div', { class: 'ck-sub', text: 'Splits (true rates on the reference deliveries)' }));
      splitTable(el.appendChild(h('div')), b, [['all', 'All (his own phase mix)'], ['rhb', 'v right-handers'], ['lhb', 'v left-handers'], ['home', 'At home'], ['away', 'Away / neutral'], ['p0', D.P.phase_labels[0]], ['p1', D.P.phase_labels[1]], ['p2', D.P.phase_labels[2]]], C);
      const kv = [];
      if (b.career) kv.push(['Career', `${b.career.wkts} wickets @ ${F.num(b.career.avg, 1)}, econ ${F.num(b.career.econ, 2)}, ${b.career.matches} matches`]);
      if (b.recent) kv.push([`Since ${D.P.pool_since}`, `${b.recent.wkts} wickets @ ${F.num(b.recent.avg, 1)}, econ ${F.num(b.recent.econ, 2)}`]);
      kv.push(['Last played', p.last_played || '–']);
      if (p.style_inferred) kv.push(['Bowling type', 'pace / spin inferred from his deliveries (no label on file)']);
      el.append(S.kv(kv));
    } });
}
/** rows + a toolbar toggle: players with no match in the last two years are hidden until asked for */
function activeFilter(sheet, all, apply) {
  const latest = D.players.reduce((m, p) => (p.last_played && p.last_played > m ? p.last_played : m), '');
  const cut = new Date(new Date(latest + 'T00:00:00Z') - 730 * 864e5).toISOString().slice(0, 10);
  const active = all.filter(p => p.last_played && p.last_played >= cut);
  const rows = () => (sheet.get('all') === '1' ? all : active);
  const tog = S.ui.toggle({ label: `Include inactive (${all.length - active.length})`, value: sheet.get('all') === '1', onChange: v => { sheet.set({ all: v ? '1' : null }); apply(rows()); } });
  tog.title = `Players with no ${NAME} since ${cut}.`;
  return { rows, tools: tog };
}
async function batters(panel, sheet) {
  await CK.load();
  const all = D.players.filter(p => p.bat && p.bat.career && p.bat.career.balls >= (isTest ? 120 : 60));
  let g = null;
  const f = activeFilter(sheet, all, r => g.setRows(r));
  g = sheet.grid(panel, { columns: forPhone(batCols(), ['name', 'avg', 'sr', 'rv', 'bpd'], { name: 128 }), rows: f.rows(), sort: '-rv', csv: `${CK.FMT}-batters.csv`, tools: f.tools, groups: ['Rating', 'Splits', 'Phases', 'By bowling type', 'Career', 'Recent'].map(id => ({ id, label: id, hidden: id === 'By bowling type' })), onRowClick: r => openBatter(r, g) });
  // #sheet=batters&pid=<id> opens that player's card (the site's jump search links here)
  const openPid = () => { const p = CK.player(sheet.get('pid')); if (!sheet.get('pid')) return; sheet.set({ pid: null }); if (p && p.bat) openBatter(p, null); };
  sheet.onState(openPid); openPid();
}
async function bowlers(panel, sheet) {
  await CK.load();
  const all = D.players.filter(p => p.bowl && p.bowl.career && p.bowl.career.balls >= (isTest ? 300 : 120));
  let g = null;
  const f = activeFilter(sheet, all, r => g.setRows(r));
  g = sheet.grid(panel, { columns: forPhone(bowlCols(), ['name', 'avg', 'econ', 'sr', 'rv'], { name: 128 }), rows: f.rows(), sort: '-rv', csv: `${CK.FMT}-bowlers.csv`, tools: f.tools, onRowClick: r => openBowler(r, g) });
  const openPid = () => { const p = CK.player(sheet.get('pid')); if (!sheet.get('pid')) return; sheet.set({ pid: null }); if (p && p.bowl) openBowler(p, null); else if (p && p.bat) openBatter(p, null); };
  sheet.onState(openPid); openPid();
}

/* ───────── Teams ───────── */
async function teams(panel, sheet) {
  await CK.load();
  panel.append(h('p', { class: 'ck-intro', html: `Each side's usual XI against every other on a neutral ground in average conditions (${F.int(D.T.rating_sims || 0)} simulated matches a pair). Team strength is not a sum of player ratings: it comes from playing the XI ball by ball. <b>Click a side</b> for its XI and bowling plan.` }));
  const rows = D.teams.map(t => Object.assign({ t }, t.rating, { name: t.name, short: t.short }));
  const g = S.grid(panel.appendChild(h('div')), { height: 'auto', search: false, chips: false, footer: false, csv: `${CK.FMT}-teams.csv`, sort: 'rank', columns: forPhone([
    { key: 'rank', label: '#', fmt: 'int', width: 40, firstDir: 1, desc: 'By wins, a draw counting half, against the full members in the table.' }, { key: 'name', label: 'Side', type: 'text', width: 190, frozen: true },
    { key: 'win_pct_fm', label: 'Win %', fmt: 'pct:1', bar: { domain: [0, 1] }, desc: 'Mean win probability against the full members in the table.' },
    ...(isTest ? [{ key: 'draw_pct_fm', label: 'Draw %', fmt: 'pct:1' }] : []),
    { key: 'win_pct', label: 'Win % v all', fmt: 'pct:1', desc: 'Against every side in the table.' },
    { key: 'bat_first_total', label: 'Bat first', fmt: 'num:0', heat: { type: 'seq' }, desc: `Mean ${isTest ? 'first-innings ' : ''}total batting first against full members.` },
    { key: 'bowl_first_total', label: 'Concede', fmt: 'num:0', heat: { type: 'seq', reverse: true }, desc: 'Mean total conceded when the opposition bats first.' },
    { key: 'net_runs', label: 'Net', fmt: 'signed:0', heat: { center: 0 } },
    { key: 'last', label: 'Last match', type: 'text', width: 100, get: r => r.t.last_match },
  ], ['name', 'win_pct_fm', 'draw_pct_fm', 'bat_first_total', 'bowl_first_total', 'net_runs'], { name: 118 }), rows, onRowClick: r => openTeam(r.t) });
  void g;
  const names = D.teams.map(t => t.name), ix = new Map(names.map((n, i) => [n, i])), M = names.map(() => names.map(() => null));
  (D.T.pairs_neutral || []).forEach(p => { const i = ix.get(p.A), j = ix.get(p.B); if (i == null || j == null) return; const dec = p.p_A + p.p_B || 1; M[i][j] = p.p_A / dec; M[j][i] = p.p_B / dec; });
  S.heatmap(panel.appendChild(h('div', { class: 'sh-card' })), { title: `Row side beats column side${isTest ? ' (draws left out)' : ''}, neutral ground`, rows: D.teams.map(t => t.short), cols: D.teams.map(t => t.short), values: M, center: 0.5, domain: [0.1, 0.9], fmt: 'pct:0', valueLabel: 'win probability', maxCell: 46,
    onCell: (i, j) => { if (i !== j) WB.activate('match', { push: true, params: { a: D.teams[i].short, b: D.teams[j].short, g: 'n' } }); } });
  // #sheet=teams&t=<short> opens that side's card
  const openT = () => { const t = CK.team(sheet.get('t')); if (!sheet.get('t')) return; sheet.set({ t: null }); if (t) openTeam(t); };
  sheet.onState(openT); openT();
}
function openTeam(t) {
  S.drawer.open({ title: t.name, sub: `Rank ${t.rating.rank} · last ${NAME} ${t.last_match}`, body: el => {
    const lu = CK.lineupFor(t), basis = CK.basis(lu);
    el.append(h('div', { class: 'ck-sub', text: `Expected XI: ${basis}` }));
    S.table(el.appendChild(h('div')), [{ key: 'k', label: '#', fmt: 'int' }, { key: 'name', label: 'Player' }, { key: 'bat', label: 'Bat avg', fmt: 'num:1' }, { key: 'sr', label: 'SR', fmt: 'num:0' }, { key: 'bowl', label: 'Bowl avg', fmt: 'num:1' }, { key: 'plan', label: CK.PH_LABEL.join(' / ') }],
      lu.order.map((id, k) => { const p = CK.player(id), pl = lu.plan.find(x => x.id === id); return { k: k + 1, name: CK.pname(id), bat: p && p.bat ? p.bat.all.avg : null, sr: p && p.bat ? p.bat.all.sr : null, bowl: p && p.bowl && pl ? p.bowl.all.avg : null, plan: pl ? CK.PH.map(q => isTest ? F.num(pl[q], 0) + '%' : pl[q]).join(' / ') : '' }; }));
    if (lu !== t.default) el.append(S.kv([[`Last XI (${t.default.date}, ${t.default.country})`, t.default.order.map(CK.pname).join(', ')]]));
    const other = Object.entries(t.by_region || {}).filter(([, x]) => x.from_match !== t.default.from_match);
    other.forEach(([reg, x]) => el.append(S.kv([[`XI in ${{ asia: 'Asian', sena: 'SENA-type', other: 'other' }[reg]} conditions (${x.date}, ${x.country})`, x.order.map(CK.pname).join(', ')]])));
    el.append(h('div', { class: 'ck-links' }, h('a', { href: CK.matchHash({ a: t.short }), text: 'Open in the Match sheet →', onclick: e => { e.preventDefault(); S.drawer.close(); WB.activate('match', { push: true, params: { a: t.short } }); } })));
    el.append(h('div', { class: 'ck-sub', text: `Squad: everyone who has played a ${NAME} for the side in the last 30 months` }));
    S.table(el.appendChild(h('div')), [{ key: 'name', label: 'Player' }, { key: 'apps', label: 'Matches', fmt: 'int' }, { key: 'last_app', label: 'Last' }, { key: 'bat_pos', label: 'Bat pos', fmt: 'num:1' }], t.squad);
  } });
}

/* ───────── Venues ───────── */
async function venues(panel, sheet) {
  await CK.load();
  const M = k => ({ heat: { center: 1 }, fmt: 'num:2', get: r => r[k] });
  sheet.grid(panel, { sort: '-matches_since_2019', csv: `${CK.FMT}-venues.csv`, columns: forPhone([
    { key: 'name', label: 'Ground', type: 'text', width: 250, frozen: true }, { key: 'country', label: 'Host', type: 'cat', width: 120 },
    { key: 'matches', label: 'Matches', fmt: 'int' }, { key: 'matches_since_2019', label: 'Since 2019', fmt: 'int' }, { key: 'last_match', label: 'Last', type: 'text', width: 96 },
    Object.assign({ key: 'rpo', label: 'Runs', group: 'Against average', desc: 'Runs per over at this ground (its host country\'s current environment plus its own terms) divided by the average full-member ground. Above 1 = higher scoring.' }, M('all_rpo_mult')),
    Object.assign({ key: 'wpo', label: 'Wickets', group: 'Against average', desc: 'Wickets per over against the average ground.' }, M('all_wpo_mult')),
    Object.assign({ key: 'rpw', label: 'Runs/wkt', group: 'Against average', desc: 'Runs per wicket against the average ground: above 1 favours batting.' }, M('all_rpw_mult')),
    Object.assign({ key: 'spo', label: 'Sixes', group: 'Against average' }, M('all_spo_mult')),
    Object.assign({ key: 'pw', label: 'Pace wkts', group: 'Pace and spin', desc: 'Wickets per over on pace deliveries against the average ground.' }, M('pace_wpo_mult')),
    Object.assign({ key: 'sw', label: 'Spin wkts', group: 'Pace and spin' }, M('spin_wpo_mult')),
    Object.assign({ key: 'pr', label: 'Pace runs', group: 'Pace and spin' }, M('pace_rpo_mult')),
    Object.assign({ key: 'sr', label: 'Spin runs', group: 'Pace and spin' }, M('spin_rpo_mult')),
    Object.assign({ key: 'lr', label: isTest ? 'Runs inns 3-4' : 'Runs chasing', group: isTest ? 'Late in the match' : 'Chasing', desc: isTest ? 'Runs per over in the third and fourth innings against the average ground.' : 'Runs per over in the second innings against the average ground.' }, M('late_rpo_mult')),
    Object.assign({ key: 'lw', label: isTest ? 'Wkts inns 3-4' : 'Wkts chasing', group: isTest ? 'Late in the match' : 'Chasing' }, M('late_wpo_mult')),
    { key: 'abs_rpo', label: 'Runs/over', group: 'Rates', get: r => r.all_rpo, fmt: 'num:2' }, { key: 'abs_rpw', label: 'Runs/wkt', group: 'Rates', get: r => r.all_rpw, fmt: 'num:1' },
  ], ['name', 'rpo', 'wpo', 'rpw'], { name: 150 }), rows: D.venues });
}

/* ───────── Diagnostics ───────── */
async function diagnostics(panel) {
  const Dg = await S.load.optional('data/diagnostics.json');
  if (!Dg) { panel.append(h('div', { class: 'sh-note', text: 'Diagnostics have not been published for this build.' })); return; }
  const W = Dg.walkforward, Mk = Dg.market, Cf = Dg.confirmed;
  panel.append(h('p', { class: 'ck-intro', html: Cf
    ? 'The first card is the evidence on match results: every match of 2019 to 2026, priced by a model that had not seen it. The rest check per-ball fit and, <b>in sample</b>, whether the simulator turns per-ball probabilities into realistic matches. The model has <b>not</b> been shown to beat the market.' : W
    ? 'The first card is the evidence on match results: a <b>walk-forward backtest</b> against a results-only Elo and a coin, on Tests the model had not seen. ' + (Mk ? 'The second compares the model with market prices where they exist. It has <b>not</b> been shown to beat the market. ' : '') + 'The rest check per-ball fit and, <b>in sample</b>, whether the simulator turns per-ball probabilities into realistic matches.'
    : 'These check fit quality and whether the simulator turns per-ball probabilities into realistic matches. They are <b>not a betting backtest</b>: nothing here compares the model with market prices.' }));
  const card = t => { const c = h('div', { class: 'sh-card' }); c.append(h('div', { class: 'sh-h', text: t })); panel.append(c); return c; };
  const ci = r => `${F.signed(r.diff, 3)} [${F.signed(r.lo, 3)}, ${F.signed(r.hi, 3)}]`;
  if (Cf) {
    const c = card(`On matches it had not seen: ${F.int(Cf.matches)} ${NAME}s of 2019 to 2026 (${F.int(Cf.decided)} decided)`);
    c.append(h('div', { class: 'sh-note', text: 'The model was fitted before each half-year on what had been bowled by then, and priced the matches that followed, with the elevens that played. The rules were written down first and the run was made once. "Old" is the model on this page until December 29, 2026. Log loss: lower is better; a coin scores 0.693 on a winner.' }));
    S.table(c.appendChild(h('div')), [{ key: 'name', label: 'Forecast of' }, { key: 'n', label: 'Matches', fmt: 'int' }, { key: 'new', label: 'This model', fmt: 'num:3' }, { key: 'old', label: 'Old', fmt: 'num:3' }, { key: 'elo', label: 'Elo', fmt: 'num:3', desc: 'Ratings from results only.' },
      { key: 'ci', label: 'This minus old [95%]', desc: 'Negative: this model is better. An interval that holds zero shows no clear difference.' }], Cf.rows.map(r => Object.assign({ ci: ci(r) }, r)));
    c.append(h('div', { class: 'ck-sub', text: 'Favourites by quoted chance (decided matches)' }));
    S.table(c.appendChild(h('div')), [{ key: 'bin', label: 'Quoted' }, { key: 'n', label: 'Matches', fmt: 'int' }, { key: 'said', label: 'Said', fmt: 'pct:1' }, { key: 'won', label: 'Won', fmt: 'pct:1' }], Cf.favourites);
    const T1 = Cf.first_innings;
    c.append(S.kv([['Best scale of the log-odds (1 = calibrated, below 1 = too sure)', `${F.num(Cf.slope[0], 2)} ± ${F.num(Cf.slope[1], 2)}`],
      ['Home sides: said to win / won', `${F.pct(Cf.home.said, 1)} / ${F.pct(Cf.home.won, 1)} (${Cf.home.matches} matches)`],
      ...(Cf.draws ? [['Draws: said / were', `${F.pct(Cf.draws.said, 1)} / ${F.pct(Cf.draws.were, 1)}`]] : []),
      ['First-innings totals inside the 5-95% range / the 25-75% range', `${F.pct(T1.in_90, 1)} / ${F.pct(T1.in_50, 1)} (${T1.n} innings; 90% / 50% if calibrated)`],
      ['First-innings totals: mean forecast minus actual', `${F.signed(T1.bias, 1)} runs`]], { cols: 2 }));
  }
  if (W) {
    const c = card(`Walk-forward backtest: ${W.matches} held-out ${NAME}s (${W.decided} decided), ${W.first} to ${W.last}`);
    c.append(h('div', { class: 'sh-note', text: W.note }));
    S.table(c.appendChild(h('div')), [{ key: 'forecaster', label: 'Forecaster' }, { key: 'll2', label: 'Two-way log loss', fmt: 'num:3', desc: 'Winner of decided matches, draws left out. Lower is better; a coin scores 0.693.' },
      { key: 'll2_scaled_lofo', label: 'Rescaled', fmt: 'num:3', desc: 'After a log-odds scale fitted on the other folds.' }, { key: 'scale', label: 'Best scale', fmt: 'num:2', desc: '1 = calibrated; below 1 = too sure.' },
      { key: 'll3', label: 'Three-way log loss', fmt: 'num:3', desc: 'Win, draw or loss, all matches.' }, { key: 'fav_said', label: 'Favourite said %', fmt: 'num:1' }, { key: 'fav_won', label: 'won %', fmt: 'num:1' },
      { key: 'home_said', label: 'Home said %', fmt: 'num:1' }, { key: 'home_won', label: 'won %', fmt: 'num:1' }, { key: 'draw_said', label: 'Draw said %', fmt: 'num:1' }, { key: 'draw_was', label: 'was %', fmt: 'num:1' }], W.table, { highlight: r => /as published/.test(r.forecaster) });
    c.append(h('div', { class: 'ck-sub', text: 'Paired differences in log loss, mean over matches with a 95% bootstrap interval (negative: the first is better)' }));
    S.table(c.appendChild(h('div')), [{ key: 'a', label: 'Forecaster' }, { key: 'b', label: 'against' }, { key: 'kind', label: '' }, { key: 'ci', label: 'Difference [95%]' }], W.paired.map(r => Object.assign({ ci: ci(r) }, r)));
    c.append(h('div', { class: 'ck-sub', text: 'Favourites by quoted chance (decided matches): the model and Elo' }));
    S.table(c.appendChild(h('div')), [{ key: 'bin', label: 'Quoted' }, { key: 'n', label: 'Matches', fmt: 'int' }, { key: 'said', label: 'Model said', fmt: 'pct:1' }, { key: 'won', label: 'won', fmt: 'pct:1' }, { key: 'n_elo', label: 'Elo matches', fmt: 'int' }, { key: 'said_elo', label: 'Elo said', fmt: 'pct:1' }, { key: 'won_elo', label: 'won', fmt: 'pct:1' }], W.favourites.filter(r => r.n || r.n_elo));
    c.append(h('div', { class: 'ck-sub', text: 'Draws, by quarter of the quoted draw chance' }));
    S.table(c.appendChild(h('div')), [{ key: 'group', label: '' }, { key: 'n', label: 'Matches', fmt: 'int' }, { key: 'said', label: 'Said', fmt: 'pct:1' }, { key: 'was', label: 'Drawn', fmt: 'pct:1' }], W.draws);
    const T1 = W.first_innings, L = W.length;
    c.append(S.kv([['Home sides: said to win / won / drawn', `${F.pct(W.home.said, 1)} / ${F.pct(W.home.won, 1)} / ${F.pct(W.home.draw, 1)} (${W.home.n} matches)`],
      ['First-innings totals inside the 5-95% range / the 25-75% range', `${F.pct(T1.in_90, 1)} / ${F.pct(T1.in_50, 1)} (${T1.n} innings; 90% / 50% if calibrated)`],
      ['First-innings totals: mean forecast minus actual', `${F.signed(T1.bias, 1)} runs`],
      ['Match length: overs simulated / actual', `${F.num(L.overs_sim, 0)} / ${F.num(L.overs_actual, 0)}`], ['Match runs: simulated / actual', `${F.num(L.runs_sim, 0)} / ${F.num(L.runs_actual, 0)}`]], { cols: 2 }));
  }
  if (Mk) {
    const c = card('Against market prices');
    const cov = (Mk.coverage || []).find(r => r.state === 'close' && r.source === 'consensus') || {};
    c.append(h('div', { class: 'sh-note', text: `${cov.matches || ''} backtest ${NAME}s have a usable closing price (Kalshi, Polymarket, Pinnacle or Betfair, from mid-2025). Consensus = median of the sources. "Minus market" is the mean log-loss difference from the consensus with a 95% bootstrap interval; negative would favour the model.${(Mk.accuracy || []).some(r => r.lo > 0 || r.hi < 0) ? '' : ' Every interval here includes zero: this sample cannot separate the model, Elo and the market.'}` }));
    S.table(c.appendChild(h('div')), [{ key: 'state', label: 'Price' }, { key: 'kind', label: '' }, { key: 'forecaster', label: 'Forecaster' }, { key: 'n', label: 'Matches', fmt: 'int' }, { key: 'log_loss', label: 'Log loss', fmt: 'num:3' }, { key: 'ci', label: 'Minus market [95%]' }],
      Mk.accuracy.map(r => Object.assign({ ci: isNum(r.minus_market) ? `${F.signed(r.minus_market, 3)} [${F.signed(r.lo, 3)}, ${F.signed(r.hi, 3)}]` : '', kind: r.kind === 'two' ? 'two-way' : 'three-way' }, r)));
    if (Mk.calibration) {
      c.append(h('div', { class: 'ck-sub', text: 'Calibration on the priced matches (slope 1 = calibrated, below 1 = too sure) and draws' }));
      S.table(c.appendChild(h('div')), [{ key: 'state', label: 'Price' }, { key: 'forecaster', label: 'Forecaster' }, { key: 'n', label: 'Matches', fmt: 'int' }, { key: 'slope', label: 'Slope', fmt: 'num:2' }, { key: 'slope_se', label: 'SE', fmt: 'num:2' }, { key: 'fav_said', label: 'Favourite said', fmt: 'pct:1' }, { key: 'fav_won', label: 'won', fmt: 'pct:1' }, { key: 'draw_said', label: 'Draw said', fmt: 'pct:1' }, { key: 'draw_was', label: 'drawn', fmt: 'pct:1' }], Mk.calibration);
    }
    const b = (Mk.betting || []).find(r => r.state === 'h24' && Math.abs(r.edge_min - 0.03) < 1e-9);
    if (b) c.append(S.kv([['Flat bets 24 hours out where the model sees an edge above 3 points', `${b.bets} bets, return ${F.spct(b.roi_flat, 0)} [${F.spct(b.roi_lo, 0)}, ${F.spct(b.roi_hi, 0)}]`],
      ['Closing-line value of those bets', `${F.spct(b.clv, 1)} [${F.spct(b.clv_lo, 1)}, ${F.spct(b.clv_hi, 1)}] (${b.clv_n} bets)`]], { cols: 2 }));
  }
  const H = Dg.holdout;
  if (H) {
    const c = card('Walk-forward holdout: per-ball log loss');
    c.append(h('div', { class: 'sh-note', text: `Trained before each cut-off, scored on the window after it (${H.folds.length > 4
      ? `${H.folds.length} cut-offs from ${H.folds[0].from} to ${H.folds[H.folds.length - 1].from}: ${F.int(H.n_balls)} balls, ${F.int(H.folds.reduce((s, f) => s + f.matches, 0))} matches`
      : H.folds.map(f => `${f.from} to ${f.to}: ${F.int(f.balls)} balls, ${f.matches} matches`).join('; ')}).` }));
    c.append(S.tiles([{ label: 'Model', value: F.num(H.logloss, 4), sub: 'nats per ball' }, { label: 'Outcome frequencies only', value: F.num(H.logloss_marginal, 4) }, { label: 'Gain', value: F.num(H.logloss_marginal - H.logloss, 4), sub: 'nats per ball' },
      { label: 'Runs per innings', value: `${F.num(H.innings_runs_expected, 1)} / ${F.num(H.innings_runs_actual, 1)}`, sub: 'expected / actual' }, { label: 'Wickets per innings', value: `${F.num(H.innings_wkts_expected, 2)} / ${F.num(H.innings_wkts_actual, 2)}`, sub: 'expected / actual' }]));
    if (H.groups && H.groups.length) {
      c.append(h('div', { class: 'ck-sub', text: 'Expected over actual on the holdout, by who is playing (1.00 = calibrated)' }));
      S.table(c.appendChild(h('div')), [{ key: 'group', label: '' }, { key: 'balls', label: 'Balls', fmt: 'int' }, { key: 'runs_ratio', label: 'Runs', fmt: 'num:3' }, { key: 'wkts_ratio', label: 'Wickets', fmt: 'num:3' }, { key: 'logloss', label: 'Log loss', fmt: 'num:4' }], H.groups);
    }
    c.append(h('div', { class: 'ck-sub', text: 'Each outcome: predicted and observed frequency' }));
        S.table(c.appendChild(h('div')), [{ key: 'cls', label: 'Outcome' }, { key: 'pred', label: 'Predicted', fmt: 'pct:2' }, { key: 'obs', label: 'Observed', fmt: 'pct:2' }, { key: 'slope', label: 'Top fifth: predicted', fmt: 'pct:2', desc: 'Mean prediction in the fifth of deliveries where the model gives this outcome its highest chance.' }, { key: 'slope_obs', label: 'Top fifth: observed', fmt: 'pct:2' }, { key: 'lo', label: 'Bottom fifth: predicted', fmt: 'pct:2' }, { key: 'lo_obs', label: 'Bottom fifth: observed', fmt: 'pct:2' }], H.classes);
  }
  if (Dg.tuning && Dg.tuning.length) {
    const c = card('Configurations tried on the holdout');
    c.append(h('div', { class: 'sh-note', text: 'Difference in log loss from the base configuration, ball by ball, with a standard error clustered by match. Negative is better. A difference inside about two standard errors is not evidence either way.' }));
    S.table(c.appendChild(h('div')), [{ key: 'name', label: 'Variant' }, { key: 'half_life', label: 'Half-life (yrs)', fmt: 'num:0' }, { key: 'll', label: 'Log loss', fmt: 'num:5' }, { key: 'd_vs_base', label: 'v base', fmt: 'signed:5' }, { key: 'd_se', label: 'SE', fmt: 'num:5' }, { key: 'verdict', label: '' }],
      Dg.tuning.map(r => Object.assign({ verdict: r.name === 'base' ? '' : !isNum(r.d_vs_base) ? '' : r.d_vs_base < -2 * r.d_se ? 'better' : r.d_vs_base > 2 * r.d_se ? 'worse' : 'no clear difference' }, r)), { highlight: r => r.adopted });
    if (Dg.adopted) c.append(h('div', { class: 'sh-note', text: 'Adopted: ' + Dg.adopted }));
  }
  const R = Dg.replay;
  if (R) {
    const c = card(`${R.label ? 'In sample: s' : 'S'}imulator replay: ${R.matches} real matches since ${R.since}, ${R.sims} simulations each`);
    c.append(h('div', { class: 'sh-note', text: R.note }));
    S.table(c.appendChild(h('div')), [{ key: 'metric', label: 'Quantity' }, { key: 'actual', label: 'Real', fmt: 'num:2' }, { key: 'sim', label: 'Simulated', fmt: 'num:2' }], R.rows);
    if (R.result_calibration) {
      c.append(h('div', { class: 'ck-sub', text: 'Pre-match win probability of the side batting first, in fifths' }));
      S.table(c.appendChild(h('div')), [{ key: 'bin', label: 'Model said' }, { key: 'n', label: 'Matches', fmt: 'int' }, { key: 'pred', label: 'Mean prediction', fmt: 'pct:1' }, { key: 'obs', label: 'Won', fmt: 'pct:1' }], R.result_calibration);
    }
    if (R.pit) S.bar(c.appendChild(h('div')), { title: 'Where real first-innings totals fell in their simulated distribution', subtitle: 'a calibrated simulator gives ten equal bars (10% each)', data: R.pit.map((v, i) => ({ label: `${i * 10}–${i * 10 + 10}%`, value: v })), fmt: 'pct:1', diverging: false });
  }
  if (Dg.shock) {
    const c = card('Conditions the model cannot see');
    c.append(h('div', { class: 'sh-note', text: Dg.shock.note }));
    c.append(S.kv(Dg.shock.rows.map(r => [r[0], r[1]]), { cols: 2 }));
  }
  if (Dg.home) {
    const c = card('Home advantage as the simulator plays it');
    c.append(h('div', { class: 'sh-note', text: Dg.home.note }));
    c.append(S.kv(Dg.home.rows.map(r => [r[0], r[1]])));
  }
  if (Dg.flow) {
    const c = card('Declarations, follow-on and time');
    c.append(S.kv(Dg.flow.rows.map(r => [r[0], r[1]]), { cols: 2 }));
  }
}

/* ───────── Method ───────── */
function method(panel) { return S.loadMarkdown(panel.appendChild(h('div')), 'data/method.md'); }

/* ───────── workbook ───────── */
const oddsSeg = S.ui.segmented({ options: [{ value: 'american', label: 'US' }, { value: 'decimal', label: 'Dec' }], value: CK.odds.mode, onChange: v => CK.odds.set(v) });
oddsSeg.classList.add('ck-odds'); oddsSeg.title = 'Fair-odds format: American (US) or decimal';
WB = CK.wb = S.workbook({
  title: isTest ? 'Test cricket projections' : 'ODI projections',
  subtitle: 'Ball-by-ball ratings and match simulator',
  meta: 'data/meta.json', actions: oddsSeg, defaultSheet: 'schedule',
  onSheet: () => { if (S.drawer.isOpen) S.drawer.close(); },
  sheets: [
    { id: 'schedule', name: 'Schedule', render: schedule },
    { id: 'match', name: 'Match', render: match },
    { id: 'batters', name: 'Batters', fill: true, render: batters },
    { id: 'bowlers', name: 'Bowlers', fill: true, render: bowlers },
    { id: 'teams', name: 'Teams', render: teams },
    { id: 'venues', name: 'Grounds', fill: true, render: venues },
    { id: 'diag', name: 'Diagnostics', render: diagnostics },
    { id: 'method', name: 'Method', render: method },
  ],
});
})();
