"""Write docs/models/<format>/data/method.md from the build's own numbers, so the page never quotes a stale figure.

Usage: python -m models.intl.method odi|test
"""
# %% imports
import json
import pickle
import sys

import pandas as pd

from models.intl.config import FORMATS, ROOT
from models.intl.final_fit import hyper
from models.intl.team import BOWLS, FRESH_DAYS, USUAL_MATCHES

ODI_BACKTEST = ROOT / "data" / "backtest" / "odi" / "results.json"
ODI_SECOND = ROOT / "data" / "backtest" / "odi" / "results_2019_2022.json"


def tuning_lines(rows):
    out = []
    for r in rows:
        if r.get("d_vs_base") is None:
            out.append(f"| {r['name']} | {r['half_life']:g} | {r['ll']:.5f} | | | |")
            continue
        d, se = r["d_vs_base"], r["d_se"]
        verdict = "better" if d < -2 * se else ("worse" if d > 2 * se else "no clear difference")
        out.append(f"| {r['name']}{' (adopted)' if r.get('adopted') else ''} | {r['half_life']:g} | {r['ll']:.5f} | {d:+.5f} | {se:.5f} | {verdict} |")
    return "\n".join(out)


# Tested and not adopted, from the stream reports of December 11 (reports/cricket-test-*-2026-12-11.md). Two-way log
# loss differences on the 136 decided walk-forward Tests unless marked "screen" (per-ball outcome screen on three
# folds, gap MSE with its SE); 95% paired bootstrap intervals; positive = worse than the model it was added to.
REJECTED = [
    ("Half-life 8 years instead of 14", "+0.008 [+0.001, +0.014]", "worse"),
    ("Half-life 5 years, penalties rescaled", "screen: gap MSE -0.0012 (SE 0.0037)", "no clear difference; not simulated"),
    ("Half-life 3 years, penalties rescaled", "screen: gap MSE +0.0024 (SE 0.0066)", "worse on the screen"),
    ("Second, 3-year memory for players", "+0.008 [-0.004, +0.019]", "no gain"),
    ("Break steps: England batting from June 2022, Pakistan pitches from October 2024", "+0.020 [-0.001, +0.041]", "worse"),
    ("Home edge on a yearly random walk", "screen: gap MSE +0.0035 (SE 0.0100)", "worse on the screen"),
    ("Heavy-tailed (Huber) season walk", "screen: gap MSE +0.0003 (SE 0.0020)", "no gain"),
    ("Team-by-year walk in the fit", "screen: gap MSE +0.0017 (SE 0.0047)", "no gain"),
    ("Team offsets from recent residuals, plus a home-edge scale", "-0.019 [-0.048, +0.008]", "gain inside noise; not adopted"),
    ("Home-edge scale alone", "-0.008 [-0.021, +0.004]", "gain inside noise; not adopted"),
    ("Run and wicket offsets by wickets fallen", "+0.006 [+0.000, +0.012]; three-way +0.012 [+0.003, +0.023]", "worse; removed"),
]

# The debutant prior for batters on match outcomes: adopted:lofo minus adopted_nodebut:lofo, 153 walk-forward Tests
# (reports/cricket-test-integration-2026-12-12.md, test I1). Positive = worse with the prior.
DEBUT = {"two": "+0.004 [-0.004, +0.012]", "three": "+0.004 [-0.010, +0.017]"}


def pct(x, d=1):
    return "" if x is None or x != x else f"{100 * x:.{d}f}%"


def wf_lines(W):
    """Walk-forward table rows for method.md."""
    f = lambda v, d=3: "" if v is None else f"{v:.{d}f}"
    rows = [f"| {r['forecaster']} | {f(r.get('ll2'))} | {f(r.get('ll2_scaled_lofo'))} | {f(r.get('scale'), 2)} | {f(r.get('ll3'))} | "
            f"{f(r.get('fav_said'), 1)} / {f(r.get('fav_won'), 1)} | {f(r.get('draw_said'), 1)} / {f(r.get('draw_was'), 1)} |"
            .replace(" /  |", " |") for r in W["table"]]
    return "\n".join(rows)


def ci(r, d=3):
    return f"{r['diff']:+.{d}f} [{r['lo']:+.{d}f}, {r['hi']:+.{d}f}]"


def test_sections(dg):
    """The Test page's account of the evidence: walk-forward backtest, market, the simulator fault, what was rejected."""
    W, Mk, sh = dg.get("walkforward"), dg.get("market"), dg.get("shock") or {}
    if not W:
        return "", ""
    pub = next(r for r in W["table"] if "as published" in r["forecaster"])
    elo = next(r for r in W["table"] if r["forecaster"].startswith("Elo (results"))
    before = next((r for r in W["table"] if "before" in r["forecaster"]), None)
    pv = {(r["b"].split(" (")[0], r["kind"]): r for r in W["paired"]}
    vs_elo, vs_coin = pv.get(("Elo", "two-way")), pv.get(("Coin", "two-way"))
    vs_before = next((r for r in W["paired"] if "before" in r["b"] and r["kind"] == "two-way"), None)
    vs_strict = next((r for r in W["paired"] if "earlier folds" in r["b"] and r["kind"] == "two-way"), None)
    T1, L, H = W["first_innings"], W["length"], W["home"]
    DB = {"said": before["draw_said"] / 100, "was": before["draw_was"] / 100} if before else {"said": None, "was": None}
    fav = "\n".join(f"| {r['bin']} | {r['n']} | {pct(r['said'])} | {pct(r['won'])} | {r['n_elo']} | {pct(r['said_elo'])} | {pct(r['won_elo'])} |"
                    for r in W["favourites"] if r["n"] or r["n_elo"])
    draws = "\n".join(f"| {r['group']} | {r['n']} | {pct(r['said'])} | {pct(r['was'])} |" for r in W["draws"])
    mk_txt, mk_short, draw_mkt = "", "", ""
    if Mk:
        cov = next((r for r in Mk["coverage"] if r["state"] == "close" and r["source"] == "consensus"), {})
        acc = [r for r in Mk["accuracy"] if r["kind"] == "two"]
        ent = Mk["entries"][0]
        name = lambda x: {"market": "Market (consensus)", ent: "Model as published", "Elo": "Elo", "coin": "Coin"}.get(x, x)
        rows = "\n".join(f"| {r['state']} | {name(r['forecaster'])} | {r['n']} | {r['log_loss']:.3f} | "
                         + ("" if r.get("minus_market") is None or r["forecaster"] == "market" else
                            f"{r['minus_market']:+.3f} [{r['lo']:+.3f}, {r['hi']:+.3f}]") + " |"
                         for r in acc if r["forecaster"] in ("market", ent, "Elo"))
        cal = {(r["state"], r["forecaster"]): r for r in Mk["calibration"]}
        cm, cc = cal.get(("close", ent), {}), cal.get(("close", "market"), {})
        b = next((r for r in Mk["betting"] if r["state"] == "h24" and abs(r["edge_min"] - 0.03) < 1e-9), None)
        pw = next((r for r in Mk["power"] if r["against"] == ent), None)
        draw_mkt = (f" On the {cm.get('draw_n', 0):.0f} priced Tests the model quoted draws at {pct(cm.get('draw_said'))} where the market quoted "
                    f"{pct(cc.get('draw_said'))}; {pct(cc.get('draw_was'))} were drawn." if cm and cc else "")
        mk_short = (f"Against market prices it has not been shown to be better or worse: {cov.get('matches', 44)} priced Tests cannot "
                    "separate the model, Elo and the market (section 12).")
        mk_txt = f"""
## 12. Against the market

Prices exist for {cov.get('matches', '')} of the backtest Tests ({cov.get('decided', '')} decided), all from mid-2025 on: Kalshi, Polymarket,
Pinnacle and Betfair, combined as the median of the sources. The model's forecasts are the walk-forward ones above. Two-way
log loss on decided matches; "minus market" is the mean difference from the consensus with a 95% interval (negative
would favour the model):

| price | forecaster | matches | log loss | minus market [95%] |
|---|---|---|---|---|
{rows}

* **The model has not been shown to beat the market**, and it has not been shown to lose to it. Every interval is about
  0.2 wide and includes zero. The same holds for Elo.
* {cov.get('matches', '')} priced Tests cannot separate the model, Elo and the market. At the model's present disagreement with the market a
  difference of {pw['mde_at_44']:.2f} in log loss is the smallest these Tests would find (80% power); about 300 priced Tests would find {pw['mde_at_300']:.2f}.""" + (f"""
* Calibration slope on the closing prices (1 is calibrated, below 1 too sure): model {cm.get('slope', 0):.2f} (SE {cm.get('slope_se', 0):.2f}), market {cc.get('slope', 0):.2f} (SE {cc.get('slope_se', 0):.2f}).
  {slope_txt(cm)} {slope_txt(cc, 'The market')}""" if cm and cc else "") + (f"""
* Betting the model's disagreements 24 hours out (edge above 3 points, flat stakes, costs included): {b['bets']} bets, return
  {100 * b['roi_flat']:+.0f}% [{100 * b['roi_lo']:+.0f}%, {100 * b['roi_hi']:+.0f}%]. Closing-line value of the same bets {100 * b['clv']:+.1f}%
  [{100 * b['clv_lo']:+.1f}%, {100 * b['clv_hi']:+.1f}%]: the prices did not move toward the model.""" if b else "") + """
* The backtest's forecasts use the XIs that played, which the market only learns at the toss. That favours the model
  against prices taken 24 hours out.
"""
    rej = "\n".join(f"| {a} | {b} | {c} |" for a, b, c in REJECTED)
    sizes = (sh.get("file") or {})
    head = f"""
## How the price is made, and how it stands

* **The price.** One model gives the chance of each outcome of a single delivery (dot, runs, extras, wicket) from the
  batter, the bowler, the ground, the host country and season, the era and the match situation. A simulator plays
  those deliveries out ball by ball, {6000:,} times per fixture, with declarations, the follow-on and the overs the
  weather leaves, plus random shocks for what the model cannot see (pitch, weather, form on the day). The share of
  simulated matches each side wins, or drawn, is the price. Lineups are the announced XI when ESPN has it, else the
  XI the side is expected to pick (section 8), adjusted to the announced squad.
{ELO_BULLET}{weather_text()[0]}* **Walk-forward result.** On {W['matches']} Tests the model had not seen ({W['decided']} decided, {W['first'][:4]} to {W['last'][:4]}), its two-way log loss is
  {pub['ll2']:.3f}, against {elo['ll2']:.3f} for a results-only Elo and 0.693 for a coin. It is behind Elo by {ci(vs_elo)} (95% interval;
  not a clear difference); against the coin it is {ci(vs_coin)}, also not a clear difference.{f" The model published before this build scored {before['ll2']:.3f} on the same matches." if before else ""}
* {mk_short or 'No market comparison is available in this build.'}
* **A simulator fault was found and fixed** (section 11): bowlers without a rating bowled almost no dot balls.
* **Tested and rejected** (section 13): shorter memories, break terms, team offsets and a home-edge walk. None
  improved held-out results by more than noise.
* **Known weaknesses** (section 15): the home edge is too large on held-out matches, draws are priced below the market
  on recent Tests, {"the weather input is not shown to improve prices" if weather_text()[0] else "there is no weather input"}, and the backtest knew the XIs that played.
"""
    body = f"""
## 11. Walk-forward backtest

{W['note']}

| forecaster | two-way log loss | rescaled | best scale | three-way log loss | favourite said / won % | draw said / was % |
|---|---|---|---|---|---|---|
{wf_lines(W)}

Two-way log loss scores the winner of decided matches (a coin scores 0.693; lower is better). "Rescaled" applies a
log-odds scale fitted on the other folds; a best scale below 1 means the forecasts are too sure. Paired differences
(mean over the same matches, 95% bootstrap interval; negative favours the published model):

{chr(10).join(f"* Against {r['b']}, {r['kind']}: {ci(r)}" for r in W['paired'])}

Favourites by quoted chance, decided matches:

| quoted | matches | model said | won | Elo matches | Elo said | won |
|---|---|---|---|---|---|---|
{fav}

Draws by quarter of the quoted draw chance:

| group | matches | said | drawn |
|---|---|---|---|
{draws}

* Home sides were quoted {pct(H['said'])} to win and won {pct(H['won'])} ({H['n']} matches): the home edge is too large out of sample.
* First-innings totals: {pct(T1['in_90'])} fell inside the simulated 5-95% range and {pct(T1['in_50'])} inside the 25-75% range
  ({T1['n']} innings); mean forecast minus actual {T1['bias']:+.1f} runs.
* Match length: {L['overs_sim']:.0f} overs and {L['runs_sim']:,.0f} runs simulated per match against {L['overs_actual']:.0f} and {L['runs_actual']:,.0f}.
{f"* With shock sizes from earlier folds only (no later fold used): {ci(vs_strict)} against the leave-one-fold-out sizes." if vs_strict else ""}

**The simulator fault that was found and fixed.** A bowler the model had no rating for (a debutant, or a part-timer
who had never bowled in a Test) was given the fit's "type unknown" bowling term. In the fit that term belongs to a
handful of bowlers whose type is not recorded and sits near zero, while every real bowling type is about -1 on
every outcome against the dot ball. Such bowlers therefore bowled almost no dot balls: on held-out deliveries they
conceded 1.6 times the model's runs and took 2.5 times its wickets. In the backtest, simulated Tests were too short
({L['overs_before']:.0f} overs against {L['overs_actual']:.0f} actual) and drew too rarely ({pct(DB['said'])} quoted, {pct(DB['was'])} drawn). An unrated bowler now bowls as the average real type of
his group (pace or spin, weighted by how often each type bowled in the last four years), or as his own known type
when the exports hold it. With the fix and held-out shocks, simulated Tests last {L['overs_sim']:.0f} overs.

**Shock sizes are now held out.** The shocks were sized in sample, where the fitted ground and season terms soak up
part of each match's conditions, which made the forecasts too sure. They are now sized on the held-out matches of the
eight folds ({sizes.get('matches', '')} Tests, {sizes.get('first', '')} to {sizes.get('last', '')}), with a new shock per batting side. In the
backtest each fold uses sizes from the other seven folds only.

**Debutant prior.** A batter without a rating starts from the average of real debutants' age and other-format
record, not from the "age unknown" level, which overstated a newcomer's chance of getting out by about 15%. It
passed its own test on debutants' innings. On match outcomes it makes no clear difference: against the same build
without it, two-way {DEBUT['two']}, three-way {DEBUT['three']} (the backtest's paired test; positive is worse). The
prior is not used for bowlers, where it failed its test.
{mk_txt}
## 13. What was tested and rejected

Each change was scored on the same held-out Tests (two-way log loss against the model it was added to, 95% interval;
positive is worse) or, where marked, on a per-ball outcome screen of three folds. None was adopted.

| change | held-out result | verdict |
|---|---|---|
{rej}

The per-ball log loss that chose the original settings barely depends on who is playing, and several of these
changes improved it while making match forecasts no better or worse. Settings are now judged on match outcomes.
"""
    return head, body


def _d(v, d=3):
    return f"{v[0]:+.{d}f} [{v[1]:+.{d}f}, {v[2]:+.{d}f}]"


def weather_text():
    """(headline bullet, section 6 bullets, weakness bullet) for the Test page from the weather tests
    (models/intl/static/weather/results_test.json), or three empty strings when that file is absent."""
    f = ROOT / "models" / "intl" / "static" / "weather" / "results_test.json"
    if not f.exists():
        return "", "", ""
    R = json.loads(f.read_text())
    M, K, W, S = R["model"], R["forecast_skill"], R["walk_forward"], R["simulator"]
    c = W["compare"]
    cd = lambda k: _d([c[k]["d_draw"], c[k]["d_draw_lo"], c[k]["d_draw_hi"]])
    runs = S["runs"]
    fc, cl_, ob, nw = runs["forecast"], runs["climatology"], runs["observed"], runs["no_weather"]
    lead = f"{M['forecast_max_lead_days']:g}"
    head = (f"* **Weather.** The time a Test has comes from the rain at the ground: the NOAA GFS forecast when the day is within "
            f"{lead} days, the ground's rain record for that time of year otherwise. On {W['tests']} Tests ({W['years'][0]} to "
            f"{W['years'][1]}) the rain measured during the match sorts drawn Tests from decided ones (AUC {W['auc']['observed']:.2f}, "
            f"against {W['auc']['country_curve']:.2f} for the host-country curve it replaces). The forecast is weaker evidence, and on "
            f"{S['tests']} held-out Tests the build with the forecast is not clearly different from the build without weather: "
            f"two-way {_d(fc['d_ll2'])}, three-way {_d(fc['d_ll3'])} (section 6).\n")
    by = "\n".join(f"  | {b['wet_hours']} | {b['n']} | {pct(b['drawn'], 0)} |" for b in W["by_observed_wet_hours"])
    simrow = lambda nm, r: (f"  | {nm} | {r['ll2']:.3f} | {r['ll3']:.3f} | {pct(r['draw_said'])} | "
                            f"{_d(r['d_ll2']) if 'd_ll2' in r else ''} | {_d(r['d_ll3']) if 'd_ll3' in r else ''} |")
    byf = "\n".join(f"  | {b['wet_hours']} | {b['n']} | {pct(b['drawn'])} | {pct(b['no_weather'])} | {pct(b['forecast'])} |"
                    for b in S["by_forecast_wet_hours"])
    sec = f"""* **Weather.** The overs available depend on the rain at the ground. Rain is counted as wet playing hours (09:00
  to 19:00 local) at the nearest weather station, summed over the five days. The overs available given that total
  are a Kaplan-Meier curve of the {M['tests']} Tests since {M['since'][:4]} with weather, weighted toward Tests with a
  similar total (a draw shows the overs a match had, a result only a lower bound). A dry match has a median of
  {M['median_overs'][0]} overs and a {pct(M['p_under_350'][0])} chance of fewer than 350; with {M['wet_hours'][3]} wet hours the median is
  {M['median_overs'][3]} and the chance {pct(M['p_under_350'][3], 0)}. Drawn share of Tests by wet hours measured during the match:

  | Wet playing hours | Tests | Drawn |
  |---|---|---|
{by}

  Before a match the wet hours are not known, so each day's are drawn at random: from what was measured on past
  Test days with a similar forecast when the day is within {lead} days (NOAA GFS runs, archived for
  {K['pairs']:,} Test days since {K['from'][:4]}), and from the ground's rain record for that half-month otherwise.
  The forecast is weak evidence. Up to six days ahead, a day forecast dry had a wet hour {pct(K['dry_forecast_wet_share'], 0)} of the time and a day
  forecast wet (over 5 mm in playing hours) {pct(K['wet_forecast_wet_share'], 0)} of the time. Each fixture's row shows what was used.
* **Weather, tested.** Walk-forward over {W['tests']} Tests ({W['years'][0]} to {W['years'][1]}, {W['draws']} drawn), scoring the draw chance
  that time alone implies, as log loss against the host-country curve (negative is better, 95% interval): the
  rain measured during the match, which is not known beforehand, {cd('C1_vs_M0')}; the rain record alone
  {cd('C2_vs_M0')}. On the {W['forecast_tests']} Tests since 2021 with an archived forecast, the forecast against the rain record:
  {cd('C3_vs_C2')}. None is a clear difference. In the simulator, on {S['tests']} held-out Tests ({pct(S['drawn'])} drawn):

  | Time available from | Two-way | Three-way | Draws quoted | Two-way against no weather | Three-way against no weather |
  |---|---|---|---|---|---|
{simrow("Host-country curve (no weather)", nw)}
{simrow("Rain record", cl_)}
{simrow("Forecast, 24 h before (published method)", fc)}
{simrow("Rain measured during the match (look-ahead)", ob)}

  The forecast version quotes fewer draws when the forecast is dry and more when it is wet:

  | Forecast wet hours (mean) | Tests | Drawn | No weather | Forecast |
  |---|---|---|---|---|
{byf}

  {S['draws_350_overs_or_more']} of the {S['draws']} draws in the backtest went {350} overs or more, so they lost little time. A weather input
  cannot find those.
"""
    weak = (f"* **Weather is in, but not shown to improve prices.** Measured rain separates draws from results; the forecast "
            f"carries part of that. On {S['tests']} held-out Tests the build with the forecast is within noise of the build "
            f"without weather, and {S['draws_350_overs_or_more']} of the {S['draws']} draws went 350 overs or more, so they lost little time to rain.")
    return head, sec, weak


def slope_txt(r, who="The model"):
    far = (1 - r.get("slope", 1)) > 2 * r.get("slope_se", 0)
    return f"{who} was too sure on these matches, by more than two standard errors." if far else f"{who}'s slope is within two standard errors of 1."


def weaknesses(dg):
    """The Test page's first known weaknesses, with this build's numbers."""
    W, Mk = dg["walkforward"], dg.get("market") or {}
    H = W["home"]
    out = [f"* **The home edge is too large on held-out matches.** Home sides were quoted {pct(H['said'])} to win and won "
           f"{pct(H['won'])} of {H['n']} walk-forward Tests. The edge is one fixed term fitted over 14 years of data; the raw edge has "
           "fallen since 2023. A walk on the edge and a scale on it were tested and did not help beyond noise (section 13)."]
    ent = (Mk.get("entries") or [None])[0]
    cal = {(r["state"], r["forecaster"]): r for r in Mk.get("calibration", [])}
    cm, cc = cal.get(("close", ent)), cal.get(("close", "market"))
    if cm and cc:
        out.append(f"* **Draws are underpriced against the market on recent Tests.** On {cm['draw_n']:.0f} priced Tests (2025-26) the model "
                   f"quoted draws at {pct(cm['draw_said'])}, the market at {pct(cc['draw_said'])}; {pct(cc['draw_was'])} were drawn. Over all "
                   f"{W['matches']} walk-forward Tests the model's draw rate matches the outcome (section 11).")
    out += [weather_text()[2] or "* **No weather input.** Overs available come from each host country's history, not from a forecast for the match.",
            "* **The backtest knew the XIs.** Walk-forward forecasts use the XIs that played. Published forecasts before the toss "
            "use the announced squad or the expected XI, so they carry selection error the backtest did not.",
            "* **Not shown to beat the market or Elo.** The model is behind a results-only Elo on held-out Tests (not a clear "
            "difference) and level with the market within very wide intervals."]
    return "\n".join(out)


def verdict(r, better="better", worse="worse"):
    """The wording rule: a difference is called better or worse only if its 95% interval excludes zero."""
    return better if r["hi"] < 0 else (worse if r["lo"] > 0 else "not separated: the interval includes zero")


def lineup_text(key, path=ROOT / "data" / "backtest" / "lineups"):
    """How many of the men who played the line-up rule names, or an empty string without the results file."""
    p = path / f"names_{key}.csv"
    if not p.exists():
        return ""
    t = pd.read_csv(p)
    t = t[(t["era"] == "2019-26") & (t["days"] != "all")]
    t = t[t["days"].map(lambda d: float(d.strip("([]").split(",")[0])) >= FRESH_DAYS[key] - 3]
    n = t["n"].sum()
    new, old = ((t[k] * t["n"]).sum() / n for k in ("expected", "region"))
    return (f"\n  For sides idle longer than that it named {new:.1f} of the eleven who played since 2019 ({n} cases); the last XI in the same\n"
            f"  part of the world, used until December 2026, named {old:.1f}.")


def odi_second(path=ODI_SECOND):
    """The second walk-forward (models/intl/backtest/odi_early.py) and both runs together, or two empty strings."""
    if not path.exists():
        return "", ""
    R = json.loads(path.read_text())
    n, L, C = R["matches"], R["loss"]["both"], R["coverage"]["in_90"]
    D = {k: dict(v["both"], diff=v["both"]["mean"]) for k, v in R["R6"].items()}
    B = {r["sides"]: r for r in R.get("by_members", [])}
    rows = "\n".join(f"| {k} | {r['n']} | {r['loss_model']:.3f} | {r['loss_Elo']:.3f} | {r['loss_blend']:.3f} | {r['slope_model']['slope']:.2f} ± {r['slope_model']['se']:.2f} |"
                     for k, r in B.items())
    a = R["R3_blend_minus_model_associates"]["new"]
    sec = f"""
**A second run, 2019 to 2022.** The same code, refitted at eight earlier cut-offs and scored on {n['new']['odis']} more ODIs. On the
{n['both']['odis']} ODIs of both runs the log loss is {L['model']:.3f} for the model, {L['Elo']:.3f} for Elo and {L['blend']:.3f} for the even blend. The model minus a
coin is {ci(D['model minus coin'])}, minus Elo {ci(D['model minus Elo'])}. The simulated 5-95% range held {pct(C['new, base']['mean'])} of the new first
innings and {pct(C['both, base']['mean'])} of both runs'. With an associate side playing, the blend beat the model by {-a['mean']:.3f} on the new ODIs
(98.3% interval {-a['hi_wide']:.3f} to {-a['lo_wide']:.3f}), which was declared beforehand; it is used for those matches (section 9).

Decided ODIs of both runs, by who played (a slope of 1 means the chances are as spread as the results warrant):

| sides | ODIs | model | Elo | blend | slope of the model |
|---|---|---|---|---|---|
{rows}
"""
    w = B.get("two associates")
    weak = (f"* **Between two associates the model says little about who wins:** log loss {w['loss_model']:.3f} on {w['n']} ODIs, a coin 0.693. Their players\n"
            f"  have few ODI deliveries, and it reads nothing else on them.\n" if w and w["loss_model"] > 0.66 else "")
    return sec, weak


def odi_sections(path=ODI_BACKTEST, second=None):
    """The ODI page's account of the walk-forward (models/intl/backtest/odi.py report): the section and the first
    known weaknesses, or two empty strings without a results file."""
    if not path.exists():
        return "", ""
    R = json.loads(path.read_text())
    A, F = R["all"], R["full_members"]
    diff = {r["comparison"]: r for r in A["diff"]}
    dfm = {r["comparison"]: r for r in F["diff"]}
    loss = "\n".join(f"| {r['forecaster']} | {r['log_loss']:.3f} | "
                     + ("" if r.get("fav_said") is None or r["fav_said"] != r["fav_said"] else f"{pct(r['fav_said'])} / {pct(r['fav_won'])}")
                     + f" | {next(x['log_loss'] for x in F['loss'] if x['forecaster'] == r['forecaster']):.3f} |"
                     for r in A["loss"] if r["forecaster"] not in ("Elo frozen at cut-off", "Elo as first declared"))
    pairs = [("model minus Elo", "model minus Elo"), ("model minus coin", "model minus a coin"), ("Elo minus coin", "Elo minus a coin"),
             ("blend minus model", "even blend of model and Elo, minus the model"), ("blend minus Elo", "the blend minus Elo")]
    diffs = "\n".join(f"| {label} | {ci(diff[k])} | {ci(dfm[k])} |" for k, label in pairs if k in diff and k in dfm)
    cal = "\n".join(f"| {r['bin']} | {r['n']} | {pct(r['said'])} | {pct(r['won'])} | {r['n_elo']} | {pct(r['said_elo'])} | {pct(r['won_elo'])} |"
                    for r in R["calibration"] if r["n"] or r["n_elo"])
    H, T, mk, mk_weak = R["home"], R["totals"], "", ""
    if R.get("market"):
        when = {"h24": "24 hours before", "pre_news": "3 hours before", "post_toss": "10 minutes before, toss known"}
        md = {(r["state"], r["comparison"]): r for r in R["market"]["diff"]}
        rows = []
        for st, label in when.items():
            m = md.get((st, "model minus market (toss known)" if st == "post_toss" else "model minus market (pre-toss)"))
            e = md.get((st, "Elo minus market"))
            if m and e:
                rows.append(f"| {label} | {m['n']} | {ci(m)} | {ci(e)} |")
        close = md.get(("post_toss", "model minus market (toss known)")) or {}
        mk = f"""
**Against the market.** Kalshi and Polymarket priced {R['priced']['n']} of these ODIs (2025 on). Log loss minus the market's on the same
matches, 95% interval; negative would favour the forecaster:

| price | ODIs | model | Elo |
|---|---|---|---|
{chr(10).join(rows)}
"""
        if close:
            mk_weak = (f"* **Not shown to beat the market.** On {close['n']} priced ODIs the model minus the market is {ci(close)} ten minutes before the "
                       f"start ({verdict(close)}).\n")
    pj = (R.get("also_proj") or {}).get("vs_base")
    plans = (f"* With each side's bowling plan taken from its earlier matches, as a live forecast has it, the log loss moves by {ci(pj)}.\n"
             if pj else "")
    narrow = ("  Those ranges are too narrow.\n" if T.get("in_90_hi", 1) < 0.9 else "")
    sh = R.get("also_shock") or {}
    shocks = (f"* Match and innings shocks sized on held-out innings, tried in place of the fitted ones, put {pct(sh['totals']['in_90'])} and "
              f"{pct(sh['totals']['in_50'])} of\n  totals inside those ranges and moved the win-chance log loss by {ci(sh['vs_base'])} ({verdict(sh['vs_base'])}). They are not used.\n"
              if sh.get("totals") else "")
    more, more_weak = odi_second(second or ODI_SECOND)
    sec = f"""
## 10. Walk-forward backtest

The model was refitted at {len(R['folds'])} half-year cut-offs and scored on the six months after each: {R['matches']} ODIs, {R['first'][:4]} to {R['last'][:4]}, {F['n']}
of them between full members. A forecast knows the XIs that played and each bowler's overs by phase, not the result
or anything later. Elo uses results only. A coin scores 0.693; lower is better.

| forecaster | log loss | favourite said / won | log loss, full members |
|---|---|---|---|
{loss}

| difference in log loss, 95% interval | all | full members |
|---|---|---|
{diffs}

Favourites by quoted chance:

| quoted | ODIs | model said | won | Elo ODIs | Elo said | won |
|---|---|---|---|---|---|---|
{cal}

* Home sides were quoted {pct(H['said'])} and won {pct(H['won'])} of {H['n']}.
{plans}* Full first innings: {pct(T['in_90'])} of totals fell inside the simulated 5-95% range and {pct(T['in_50'])} inside the 25-75% range
  ({T['n']} innings); mean forecast minus actual {T['bias']:+.1f} runs.
{narrow}{shocks}{mk}{more}"""
    e, c = diff["model minus Elo"], diff["model minus coin"]
    weak = (f"* **On held-out ODIs the model minus a results-only Elo is {ci(e)}** in log loss ({verdict(e)}), and minus a coin\n"
            f"  {ci(c)} ({verdict(c)}). Section 10.\n{more_weak}{mk_weak}"
            "* **The backtest knew the XIs and the bowling plans.** Published forecasts before the toss use the announced squad or the\n"
            "  expected XI, so they carry selection error the backtest did not.")
    return sec, weak


def main(key):
    fmt = FORMATS[key]
    test = key == "test"
    ex = fmt.export
    m = pd.read_parquet(fmt.proc / "matches.parquet")
    with open(fmt.proc / "model.pkl", "rb") as fh:
        MD = pickle.load(fh)
    dg = json.loads((ex / "diagnostics.json").read_text()) if (ex / "diagnostics.json").exists() else {}
    if "priors" in hyper(fmt)[1]:      # a model with sized priors has a page of its own
        from models.intl import method_sized
        text = method_sized.page(key, fmt, MD, dg, m, len(json.loads((ex / "teams.json").read_text())["teams"]), weather_text() if test else ("", "", ""),
                                 lineup_text(key), ELO_SCHEDULE if test else ELO_SCHEDULE_ODI)
        (ex / "method.md").write_text(text)
        (ex / "schema.md").write_text(schema(test))
        print(f"{key}: method.md written ({len(text):,} chars)")
        return
    head, evidence = test_sections(dg) if test else ("", "")
    odi_evidence, odi_weak = ("", "") if test else odi_sections()
    sh_file = (dg.get("shock") or {}).get("file")
    shock_how = ("The sizes come from held-out matches: each walk-forward fold's residuals on the six months after its "
                 "cut-off, pooled over the eight folds, which also adds a shock per batting side. In-sample sizes were smaller "
                 "(fitted ground and season terms absorb part of a match's conditions) and made the model too sure."
                 if sh_file else "The estimate is in-sample: fitted ground and season terms absorb part of a match's\n"
                 "conditions, so the match-level spread is if anything understated.")
    weak = weaknesses(dg) if (test and evidence) else odi_weak
    H, lam = hyper(fmt)
    ho, rp = dg.get("holdout") or {}, dg.get("replay") or {}
    n_teams = len(json.loads((ex / "teams.json").read_text())["teams"])
    name = "Test" if test else "ODI"
    other = "ODI" if test else "Test"
    phases = ("new ball (the ball's first 20 overs), middle (21-55) and old ball (56-80); the second new ball at 80 overs starts the cycle again"
              if test else "powerplay (overs 1-10), middle (11-40) and death (41-50)")
    rp_rows = "\n".join(f"| {r['metric']} | {r['actual']:.1f} | {r['sim']:.1f} |" for r in rp.get("rows", []))
    cal = "\n".join(f"| {c['bin']} | {c['n']} | {100 * c['pred']:.0f}% | {100 * c['obs']:.0f}% |" for c in rp.get("result_calibration", []))
    shock = "\n".join(f"* {a}: {b}" for a, b in (dg.get("shock") or {}).get("rows", []))
    home = "\n".join(f"* {a}: {b}" for a, b in (dg.get("home") or {}).get("rows", []))
    flow = "\n".join(f"* {a}: {b}" for a, b in (dg.get("flow") or {}).get("rows", []))
    used = lambda k: k in lam
    grp = {g["group"]: g for g in ho.get("groups", [])}
    assoc = ""
    if "With an associate side" in grp and "Between full members" in grp:
        a_, f_ = grp["With an associate side"], grp["Between full members"]
        assoc = (f" On the holdout the model expected {100 * (a_['wkts_ratio'] - 1):+.0f}% wickets in matches with an associate side "
                 f"and {100 * (f_['wkts_ratio'] - 1):+.0f}% in matches between full members: treat associate projections with care.")
    holdout_line = "" if not ho else (
        f"On the holdout the adopted model scores {ho['logloss']:.4f} nats per ball against {ho['logloss_marginal']:.4f} for outcome\n"
        f"frequencies alone. It expected {ho['innings_runs_expected']:.1f} runs and {ho['innings_wkts_expected']:.2f} wickets per innings; the innings\n"
        f"produced {ho['innings_runs_actual']:.1f} and {ho['innings_wkts_actual']:.2f}.")

    situation_odi = """| innings x over, innings x phase x wickets, innings x over x wickets | match situation: the intent and risk at every point of a 50-over innings (cell terms shrink toward the additive ones) |
| phase x required-rate bucket (second innings) | **chase pressure** |"""
    situation_test = """| innings (1-4) x over bucket, innings x ball phase x wickets, innings x over bucket x wickets | match situation: new ball, old ball, second new ball, top order or tail, in each innings of the match |
| overs already bowled in the match; the same x spin | **pitch wear**: batting changes as the surface ages, and spin gains more than pace |
| first innings: runs on the board x wickets; second innings: lead x wickets | **position**: sides bat differently at 450 for 3 than at 150 for 3 |
| third innings: lead x wickets | setting a target, including the push before a declaration |
| fourth innings: runs needed x wickets; runs needed per over left x overs left | **the chase or the block**: going for a target, or batting out time |
| pace / spin x overs the bowler has already bowled in the innings | **spell length** |
| a recognised batter with 7, 8 or 9 wickets down | batting with the tail |"""

    text = f"""# {name} ball-by-ball projection model: method

This page explains every step that produces the numbers on the site, what the columns mean and where the model
is weak. It is written by the build, so the figures below are this build's.

The model extends the T20 (IPL) workbook's approach to {'five-day' if test else '50-over'} cricket: one model of what happens on a single
delivery, fitted on every delivery at once, then a simulator that plays those deliveries out as whole matches.
{head}
## 1. Data

* Every men's {name} on cricsheet.org with ball-by-ball data: {len(m):,} matches from {m['date'].min().date()} to
  {m['date'].max().date()}, {MD['n']:,} deliveries in the fit{'' if test else f" ({int(m['reduced'].sum())} rain-shortened or abandoned matches are left out of the fit: an over means something else in a shortened game)"}.
  Cricsheet withholds Afghanistan's matches, so Afghanistan cannot be rated or simulated.
* One row per delivery with the state before it: innings, over, wickets, score, {'lead, target, overs bowled in the match so far, ' if test else 'target, '}striker,
  non-striker, bowler, balls the striker has faced, {'overs the bowler has bowled in the innings, ' if test else ''}outcome, extras and dismissal.
* Grounds are merged across spellings and renamings and mapped to a host country. Batting hand and bowling type come
  from the T20 workbook's curated file, then cricketdata's player table. Bowlers with no label are classed pace or
  spin by a classifier on how their deliveries behave and flagged as inferred.
* Upcoming fixtures and announced XIs come from ESPN's public cricket scoreboard API (section 9).

## 2. Outcome classes

Each delivery is one of 11 classes: wide, no-ball, bye or leg-bye, bowler wicket (bowled, caught, lbw, stumped, hit
wicket), run out, and bat runs 0, 1, 2, 3, 4, 6 (fives count as fours). How many runs a wide, no-ball, bye or run
out is worth, and which batter a run out removes, come from small tables of recent {name}s.

## 3. The probability model (one model, fitted jointly)

The chance of each class is a softmax over 11 logits (the dot ball is the reference). Each logit is a **sum of
additive terms**, all estimated together in one penalised multinomial logistic regression:

| term | what it captures |
|---|---|
{situation_test if test else situation_odi}
| phase x balls-faced bucket | the **settling curve**: a new batter scores slower and gets out more |
| bowling type; type x phase; type x left-handed batter | pace against spin overall and by phase, and the hand match-up |
| calendar year; year x phase; year x spin | the **era**: how the game as a whole has moved ({'more attacking batting, shorter matches' if test else 'two new balls, fielding rules, higher scoring'}). A random walk: each year is tied to the one before |
| host country; country x spin; country x phase | the **conditions** of a country: its pitches, its ball, its climate |
| host country x season; the same x spin | how a country's conditions drift. A random walk from that country's previous season |
| ground; ground x {'third and fourth innings' if test else 'second innings'}; ground x spin | ground effects on top of the country, {'late in the match' if test else 'chasing'}, and for spin |
| batting side at home; bowling side at home; each x spin | **home advantage** (a neutral ground is the reference) |
| batter: overall, {'v the new ball, v the old ball' if test else 'powerplay, death'}, v spin, first {fmt.early_bf} balls, away from home; v each of six bowling types | batter skill and its splits. The by-type split is shrunk hardest |
| bowler: overall, {'new ball, old ball' if test else 'powerplay, death'}, v left-handers, away from home | bowler skill and its splits |
| batter role, role x experience, age, team{', other-format record' if used('xf') else ''}; the same for bowlers | the **prior** a small sample shrinks toward |

Phases are the {phases}.

Because batter, bowler, ground, country, season and era terms are fitted at the same time, each is measured net of
the others. A batter's rating is adjusted for the bowlers he faced, where he faced them and when.

**Shrinkage.** Every term carries a ridge penalty. A player with few balls is pulled toward players like him: the
same batting role (from his batting position) or bowling role (pace or spin, by workload), the same experience, the
same age band and the same national side. The team term matters in internationals: an unknown Australian is a
better bet than an unknown player from a side that loses more. {'A player new to ' + name + 's also inherits a prior from his ' + other + ' record.' if used('xf') else 'A prior from the player' + chr(39) + 's ' + other + ' record was tested and did not improve the holdout, so it is left out.'}

**Nothing looks ahead.** Role, experience, age and team are measured as of each delivery (role from the innings he
has played so far, experience from the balls he has faced or bowled so far). The holdout therefore never sees a
player's future, and "inexperienced" is not defined by players who failed and were dropped.

**Recency.** Each delivery is weighted by 0.5^(age / {H:g} years).

**Inactivity.** A player with no international in either format for over a year has his individual rating decayed
toward his prior by exp(-(gap - 1) / 2), gap in years.

**Uncertainty.** A diagonal Laplace approximation gives a posterior SD for every coefficient. The ± on a player's
rating redraws his own coefficients from it. It ignores the other terms, so it is somewhat too small.

## 4. How the settings were chosen

Two walk-forward folds: train on everything before a cut-off, score per-ball log loss on the window after it
({'; '.join(f"{f['from']} to {f['to']}: {f['balls']:,} balls, {f['matches']} matches" for f in ho.get('folds', []))}). An unseen
season takes its country's latest training season, which is what a projection does. Each variant is compared with
the base ball by ball, with a standard error clustered by match. This is a check of fit quality, not a betting
backtest.{' Settings are now judged on match outcomes in the walk-forward backtest (section 11).' if evidence else ''}

| variant | half-life | log loss | v base | SE | verdict |
|---|---|---|---|---|---|
{tuning_lines(dg.get('tuning', []))}

Adopted: {dg.get('adopted', '')}.

{holdout_line}

## 5. Conditions the model cannot see

Both sides of a match share a pitch and weather. The model measures that as the covariance between the two sides'
residual runs and wickets (actual minus expected, summed over each innings), on recent matches between full members.
It becomes a match-level shock on two axes of the logits, scoring shots and wickets, drawn once per simulated match
and applied to every ball. What is left of an innings' residual variance after sampling noise and the shared part
becomes an innings-level shock. {shock_how} This build:

{shock}

**Home advantage.** {'Tests are almost never played on neutral ground, so a batting-at-home and a bowling-at-home term cannot be told apart from the overall level. The model carries one signed home edge instead (plus its spin part): it helps the home side with bat and ball by the same amount on the logit scale, and a neutral ground sits half-way.' if test else 'ODIs are played on neutral ground often enough (World Cups, the UAE, associate events) to fit a batting-at-home and a bowling-at-home term separately, each with a spin part.'} Each player also has his own shrunk away-from-home split.
{(dg.get('home') or {}).get('note', '')}

{home}

**Pitch dial.** The simulator's pitch options move along those axes: *flat* is one match SD easier to score on and
harder to take wickets on, *hard to bat on* the reverse, *green seamer* adds the pace-wicket gap between the most
seam-friendly fifth of grounds and the average, *dry, turning* the same for spin. {'' if test else '**Dew** shifts second-innings scoring by the 90th or 10th percentile of the real match-level chase advantage. '}These are scenario
dials, not forecasts for a match.
"""
    if test:
        text += f"""
## 6. Time, declarations and the follow-on

A Test is a race against time, and cricsheet does not say which ball was bowled on which day. The model therefore
works in overs.

* **Overs available.** A drawn Test shows how many overs the match had room for; a Test with a result only shows
  that it had at least that many. A Kaplan-Meier estimate by host country (shrunk toward the pooled curve) turns
  that into a distribution of overs available, which carries the country's weather and over rates. Each simulated
  match draws from it and is drawn when the overs run out. {"For a scheduled fixture the weather at the ground replaces this curve (next point); the curve remains for a custom match. " if weather_text()[1] else ""}The **time** dial replaces the draw with a full 450
  overs, or removes half a day, a day or two days.
{weather_text()[1]}* **Declarations.** A logistic model on over-end states of the first three innings: runs or lead, wickets, overs
  left and, in the third innings, the runs per over the target would ask.
* **Follow-on.** A logistic model on the lead, the overs the bowlers have just bowled and the time left.
* **Bowling.** No fixed schedule exists in a Test. Each bowler has a share of the side's overs with the new, middle
  and old ball. Two bowlers operate at a time, one from each end; a spell ends with a chance that depends on its
  length and on pace or spin, and the next bowler is drawn by share. The second new ball at 80 overs resets both
  ends. Spell length feeds back into the per-ball model.

{flow}
"""
    text += f"""
## {'7' if test else '6'}. Player ratings ("true" stats)

Ratings are stated in **reference conditions**: every delivery between full members since {fmt.ref_since} is
re-evaluated with the player swapped in (as batter or bowler), keeping the real opponent, ground, era and match
state, and the model's probabilities are averaged. That gives context-neutral, opposition-adjusted rates.

* Batters: `avg` (runs per dismissal), `sr` (runs per 100 balls), balls per dismissal, boundary and dot rates.
  Bowlers: `avg` (runs per wicket), `econ`, balls per wicket.
* **Value** is runs against the average player on the same deliveries, with a dismissal priced in runs:
  {'the reference runs per wicket' if test else 'the drop in expected runs still to come at that over and wickets down, from a resources table of recent first innings'}.
* Splits: *all* uses the player's own recency-weighted mix of phases; phase columns use every reference delivery of
  that phase; pace / spin, right / left-hander and home / away restrict to those deliveries.

## {'8' if test else '7'}. Teams

* Before a squad is named, a side that has played in the last {FRESH_DAYS[key]} days is expected to keep its last XI. Any other
  side gets its usual XI: the eleven it picked most over its last {USUAL_MATCHES} matches, a selection counting half as much
  for every two matches back, with at least {BOWLS[key][1]} regular bowlers.{lineup_text(key)}
  The batting order goes by each player's usual place: mostly where he went in the last time (0.7), the rest from the few times
  before it. An innings far above a tail-ender's place, as a night-watchman's, is left out. A man who has yet to bat for the side
  goes in where his record in all cricket puts him.
* {'Bowling shares are each bowler' + chr(39) + 's share of the side' + chr(39) + 's overs by ball phase over its last 30 matches, weighted to the recent ones.' if test else 'Bowling plans turn each bowler' + chr(39) + 's usual overs by phase (last 30 matches, weighted to the recent ones) into whole overs that fill 10 / 30 / 10 with at most 10 a bowler. A captain rule then assigns the overs so nobody bowls two in a row.'}
* Team strength is not a sum of player ratings: the Teams sheet plays every pair of the {n_teams} sides on neutral
  ground.

## {'9' if test else '8'}. Simulator

One engine, `docs/models/cricket/sim.js`, runs in the browser and in the build (under node), so a published number
and a number you re-run come from the same code. Ball by ball: the class probabilities are the softmax of the sum of
the tables above for the current striker, bowler, over, wickets and match state, plus the match{', batting-side' if evidence else ''} and innings shocks
and any dials. Strikers rotate on odd runs and at the end of each over; a wicket brings in the next batter.
{'An innings ends all out, on a declaration, when the target is reached or when time runs out; the follow-on, innings victories, ties and draws follow the laws.' if test else 'A no-ball gives a free hit; the chase stops at the target; a tie stands as a tie.'}

Outputs: {'win, draw and tie probabilities, first-innings totals and lead, second-innings totals, match runs, overs and the day the match ends,' if test else 'win and tie probabilities, totals batting first, first-ten-over runs, margins,'} fall of the first wicket, fours and sixes, and for every player the distribution of
runs, boundaries, wickets and runs conceded, plus the chance of being his side's top scorer or top wicket-taker in
its first innings.

## {'10' if test else '9'}. Schedule

Fixtures are read from ESPN's cricket scoreboard API: series are found by scanning the calendar ahead, then each
match is read from its series. A fixture is mapped to the model's sides and ground (by name, then by city), the home
side is the one whose country hosts, and each side gets the announced XI once ESPN has it (within three days of the
start) or the XI it is expected to pick (section {'8' if test else '7'}). Each fixture is simulated before play; a match in progress
keeps its pre-match view. Sides without data are listed and not simulated.
{ELO_SCHEDULE if test else ELO_SCHEDULE_ODI}{evidence}{odi_evidence}
## {('14' if evidence else '11') if test else ('11' if odi_evidence else '10')}. Simulator replay{' (in sample)' if evidence or odi_evidence else ''}

{rp.get('note', '')}

{rp.get('matches', 0)} matches since {rp.get('since', '')}, {rp.get('sims', 0)} simulations each:

| quantity | real | simulated |
|---|---|---|
{rp_rows}

Pre-match win probability of the side batting first, in fifths:

| model said | matches | mean prediction | won |
|---|---|---|---|
{cal}

## {('15' if evidence else '12') if test else ('12' if odi_evidence else '11')}. Known weaknesses

{weak or '* No market comparison has been run. Nothing here shows the model beats a price.'}
* Afghanistan is missing from the data. Associates play few matches and lean on their priors.{assoc}
* No ball tracking: "expected" means expected given the situation, opposition, ground and era, not line and length.
* Fielding, keeping and captaincy are not modelled separately.
* {'Day-night Tests are not flagged in the data and are treated like any other.' if test else 'Day and day-night matches are not distinguished beyond each ground' + chr(39) + 's second-innings term.'}
* {'The time model is in overs, not clock time: no sessions, no bad light, no new-day effect. A captain is taken to know how many overs the match has left.' if test else 'Rain is not simulated: every match runs its full 50 overs, with no DLS.'}
* {'Bowling changes follow shares and spell lengths, not the match: a captain does not turn to his best bowler when a stand builds. Batting orders do not flex (no nightwatchman).' if test else 'Bowling plans are fixed before the match and do not react to it. Batting orders do not flex.'}
* An expected XI rests on past selections. Injuries, rest and retirements since the side last played are not known
  until a squad or an XI is announced.
* A player's rating in a format rests on that format alone{' plus a prior from his ' + other + ' record' if used('xf') else ''}. T20 form is not used.
* The season and year environments are frozen at their latest values for projections.
* Uncertainty bands understate the true uncertainty.
"""
    (ex / "method.md").write_text(text)
    (ex / "schema.md").write_text(schema(test))
    print(f"{key}: method.md written ({len(text):,} chars)")


def schema(test):
    ph = "new ball / middle / old ball" if test else "powerplay / middle / death"
    return f"""# Data files

All under `data/`. Player ids are cricsheet register ids; an id starting `espn:` is a player in an announced XI
that cricsheet has no record of.

## schedule.json
`generated_utc`, `source`, `sims_per_fixture`, `fixtures[]`:

| field | meaning |
|---|---|
| `id`, `url` | ESPN event id and scorecard link |
| `date`, `start_utc`, `end_utc` | first day (local) and the feed's start and end times |
| `series`, `desc`, `status`, `status_text` | series name, "2nd Test", `pre` or `in`, the feed's status line |
| `A`, `B`, `home` | the two sides (home side first when the host is one of them) and which is at home (`A`, `B` or null) |
| `venue_name`, `city`, `country`, `venue`, `env_known` | the ground as the feed names it, its host country, the model's ground id (null if the model has no record of it) and whether the model has an environment for the country |
| `modelled`, `reason` | false with a reason when a side has no data |
| `lineups.A / .B` | `order` (11 ids, batting order), `plan` (bowling plan), `roles` and `names` for unrated players, `source` |
| `toss` | `winner`, `decision`, `bat_first` once known |
| `proj` | pre-match simulation: `p_A`, `p_B`, `p_draw`, `p_tie`, `match_runs`, `match_sixes`{', `lead1_mean`, `overs_mean`, `day[]` (share ending on each day)' if test else ''}, and per side `bat_first_total`, `t1_mean`, `t1_q` (5/25/50/75/95th percentiles), `top_bat[]`, `top_bowl[]`{'; `elo_blend` (`weight`, `elo_p_A`, `as_of`, and the `simulator` `p_A`, `p_B` before blending) only when the Elo blend is switched on' if test else ''} |
| `market` | what the exchanges quoted at `at`, before the match: `p_A`, `p_draw` (Tests), `p_B` (the middle of the best bid and offer, scaled to add up to 1, averaged over `from[]`: each exchange's `A`, `draw`, `B` as [bid, offer], its `volume` and the `unit` of that) |
| `raw` | the feed fields kept so a later run can retain the fixture if the feed drops out |

## teams.json
`teams[]` in rating order: `name`, `short`, `region`, `matches` (last 30 months), `last_match`, `default` and
`by_region.{{asia,sena,other}}` lineups (`order`, `plan`, `date`, `country`, `from_match`), `squad[]` (`id`, `name`,
`apps`, `last_app`, `bat_pos`, `usage` = {'share of the side' + chr(39) + 's overs by ball phase' if test else 'overs per match by phase'}), and `rating`
(`rank`, `win_pct_fm`, `draw_pct_fm`, `win_pct`, `bat_first_total`, `bowl_first_total`, `net_runs`).
`pairs_neutral[]` holds every pair's neutral-ground probabilities. `region_of` maps a host country to its conditions
group. A bowling plan entry is `{{id, {'nb, mid, old' if test else 'pp, mid, death'}}}`: {'shares (%) of the overs with the ' + ph if test else 'whole overs in the ' + ph}.

## players.json
`players[]`: identity (`id`, `name`, `team`, `bat_hand`, `bowl_type`, `bowl_group`, `bowl_subtype`, `style_inferred`,
`age`, `last_played`, `in_squad`), then `bat` and `bowl` blocks. Each block has splits `all`, `p0`, `p1`, `p2`
({ph}), and `pace` / `spin` / `home` / `away` (batting) or `rhb` / `lhb` / `home` / `away` (bowling). A batting split
holds `avg`, `sr`, `out_pct`, `bnd_pct`, `six_pct`, `dot_pct`, `rv100`; a bowling split `avg`, `econ`, `sr` (balls per
wicket), `wkt_pct`, `dot_pct`, `bnd_pct`, `rv_over`. `vs_avg` is the same metric minus the average player's on the
same deliveries, `sd` the posterior SDs, `by_type` the batter's record against each bowling type, `career` and
`recent` the raw record, `role`, and `inactive_factor` where a man's rating has shrunk for want of matches. Top level: `avg_bat`, `avg_bowl` (reference averages),
`phase_labels`, `runs_per_wicket_ref`, `ref_since`, `pool_since`.

## venues.json
`venues[]`: `venue` (id), `name`, `city`, `country`, `matches`, `matches_since_2019`, `last_match`, then for
`all`, `pace`, `spin`, `early`, `late`: `*_rpo` (runs per over), `*_wpo` (wickets per over), `*_rpw` (runs per
wicket), `*_spo` (sixes per over) and each with `_mult` against the average full-member ground. `countries[]` gives
the same for each host country without a ground term; `neutral_reference` the averages.

## sim_params.json
Everything `../cricket/sim.js` needs: situation tables (`base`, `ipw`, `bf`{', `mo`, `mo_spin`, `pos12`, `lead3`, `need4`, `rr4`, `spell`, `tail`' if test else ', `chase`'}), bowling-type
tables, `env` per host country (plus `_default`), `venues`, `ha` (home advantage), `batters`, `bowlers`, role priors
and `team_prior` for unrated players, `extras`, `shock` (axes and Cholesky factors), `conditions` (pitch{'' if test else ' and dew'} dials){', `avail_q` (overs available by host country) and `flow` (declaration, follow-on and spell models)' if test else ''}.
Every vector has 11 entries in the order of `classes`.

## diagnostics.json, meta.json, ids.json, method.md
Diagnostics: `holdout`, `tuning[]`, `adopted`, `replay`, `shock`{', `flow`' if test else ''}. Meta: build stamp, counts, adopted settings,
file sizes, simulator speed. `ids.json`: `cricinfo` (ESPN / Cricinfo id to cricsheet id) and `names`.
{ELO_SCHEMA if test else ELO_SCHEMA_ODI}"""


# the Test schedule's optional Elo blend (models/intl/elo_blend.py), switched on in .github/workflows/cricket-schedule.yml
ELO_BULLET = """* **Elo blend.** The scheduled refresh blends each Test's two-way price with a results-only Elo rating frozen at
  the build's data cut-off: half each on the log-odds, the draw kept from the simulator. On 297 held-out Tests from
  2019 (258 decided) it beat the simulator alone by 0.016 two-way [-0.031, -0.001] and was level with Elo (section 10).
"""
ELO_SCHEDULE = """
The scheduled refresh sets `INTL_TEST_ELO_BLEND=0.5`: each Test's two-way price is then blended with a results-only
Elo rating frozen at the build's data cut-off (`elo.json`). The two log-odds are averaged and the draw stays the
simulator's; `proj.elo_blend` keeps the simulator's own chances. Declared and scored in
`reports/cricket-test-books-2026-12-20.md`. The Match sheet shows the simulator alone.
"""


ELO_SCHEDULE_ODI = """
When an associate side plays, the scheduled refresh (`INTL_ODI_ELO_BLEND=0.5`) averages the log-odds of each side's chance
with a results-only Elo rating frozen at the build's data cut-off (`elo.json`); a tie keeps the simulator's chance.
`proj.elo_blend` keeps the simulator's own chances. Declared and scored in
`reports/cricket-odi-walkforward-2019-2022-2026-12-22.md`. Between full members the price is the simulator's alone, and the
Match sheet always shows the simulator alone.
"""


ELO_SCHEMA_ODI = """
## elo.json
Results-only Elo after every ODI to `as_of` (the build's data cut-off): `K`, `H` (home points), `decay`, `ratings`
(side to rating), `other` (a side with no ODI yet). Read by `models/intl/elo_blend.py` only when `INTL_ODI_ELO_BLEND` is set,
for matches with an associate side.
"""


ELO_SCHEMA = """
## elo.json
Results-only Elo after every Test to `as_of` (the build's data cut-off): `K`, `H` (home points), `decay`, `ratings`
(side to rating). Read by `models/intl/elo_blend.py` only when `INTL_TEST_ELO_BLEND` is set; the published
projections are the simulator's alone otherwise.
"""


if __name__ == "__main__":
    for k in (sys.argv[1:] or ["odi", "test"]):
        main(k)
