# Test cricket model: plan to get from "loses to Elo" to "tested against the market"

Written December 11, 2026. This is the working brief for the Test model in `models/intl/`. Every agent on this
work reads it first.

## Goal

Price Test matches as well as the market, then better. The yardsticks, in order: a coin, a results-only Elo,
the market's closing price. The model has to clear each before the next means anything.

## Where the model stands

Walk-forward backtest, eight half-year cut-offs from January 2023, every Test to November 2026, real XIs. The
model is refitted on data before each cut-off and never sees the matches it prices.

| 153 Tests, 136 decided | Model | Elo | Coin |
|---|---|---|---|
| Two-way log loss (winner, draws left out) | 0.706 | 0.607 | 0.693 |
| Favourite quoted / won | 75.5% / 64.0% | 72.8% / 69.1% | |
| Home side quoted / won | 59.5% / 51.6% | | |
| Draws quoted / actual | 5.4% / 11.1% | | |

In a blend, Elo takes weight 0.86 and the model −0.10 (±0.20). On matches the model was fitted to it scores
0.558, so its match-level skill does not carry to unseen matches.

Known faults:

1. **Too sure.** Simulator shocks are sized in sample and there is no shock per side. Sizing them on held-out
   matches and adding a batting-side shock moves 0.706 to 0.666.
2. **One fixed home edge.** The model expects home sides to make 18% more runs per wicket; held-out Tests since
   2023 show 9%. The raw edge was 36% in 2017-20, 21% in 2021-22, 4-13% since.
3. **Team strength moves too slowly.** South Africa's batting went from 21.7 to 36.1 runs per wicket between
   consecutive two-year spans; the model went from 25.6 to 31.0. Ratings carry a 14-year half-life.
4. **Drift is assumed smooth.** Season and country terms are Gaussian random walks with a stiff penalty (3000).
   Real changes come in jumps: a new ball, a rule, a coach, a board deciding to prepare turning pitches.
5. **Conditions shocks are the same everywhere.** Time lost and pitch variance differ by ground and month.
6. **Settings were chosen on per-ball log loss**, which barely depends on who is playing: removing every player
   term costs 0.26%. The 14-year half-life won by 0.0003.
7. **Stale XIs.** Before ESPN posts an XI the model reuses the last one, injured players included.
8. **No market comparison exists.**

Ruled out: a fitting or convergence fault, a pipeline fault, a bias toward fast scorers, player dismissal form
carrying forward, thin-record players being badly underrated.

## How changes are judged

* **Primary: held-out outcome loss.** Match winner (two-way log loss), result with the draw (three-way), and
  first-innings totals. Walk-forward on the same eight folds. Baseline to beat: 0.706; target: under Elo's 0.607.
* **Market.** On every match with a usable pre-match price: model against the price, log loss and return after
  costs. This becomes the primary measure once enough priced matches exist.
* **Per-ball log loss is a sanity check.** A change must not make it clearly worse. It no longer picks settings.
* **No tuning on the scored matches.** 136 decided Tests is a small sample. Any setting picked on outcome loss
  is picked on the other folds and scored on the one left out. Report that number, not the in-sample best.
* **Declare the test first.** Write down what is being tested and what would count as a pass before running it.
  Report failures and nulls as plainly as wins.

## Work

### Wave 1: foundations (parallel, each owns its own files)

| # | Stream | Owns | Done when |
|---|---|---|---|
| 1 | Backtest harness | `models/intl/backtest/` | One command reproduces the table above from fold fits; scores any variant; Elo and market benchmarks built in |
| 2 | Market prices | `models/intl/market/` | Historical Test match prices from Kalshi, Polymarket and OddsPapi (Pinnacle, Betfair Exchange) captured raw, normalised to a no-vig pre-match price per match, with a coverage report |
| 3 | Breaks: reports and tests | `models/intl/breaks/`, `reports/` | A dated list of rule, ball, pitch-policy and team-regime changes with sources; each tested on the ball data; a spec for the ones that hold |
| 4 | Time and conditions by ground | `models/intl/conditions/` | Overs available and shock size by ground and month, tested out of sample against the current by-country version |
| 5 | Squads | `models/intl/schedule.py` | Pre-XI lineups drawn from the announced squad; unavailable players never picked |

### Wave 2: model changes (after the harness lands; each scored on outcome loss)

| # | Stream | Notes |
|---|---|---|
| 6 | Simulator uncertainty | Batting-side shock; all shocks sized out of sample; sizes and time lost by ground from stream 4 |
| 7 | Team strength and home edge | A results signal: team strength that moves at the speed results justify; home edge that varies by era |
| 8 | Memory and breaks in the ball model | Half-life and penalties re-chosen on outcome loss; heavy-tailed walks or step terms at the breaks stream 3 confirms; team-by-season terms |
| 9 | Market scoring | Join stream 2 prices to backtest forecasts; log loss and return after costs |
| 10 | Integration | Rebuild the published model, method page, diagnostics and tests |

## Rules for everyone on this

* Nothing looks ahead. A forecast for a match uses only what was known before it started.
* Do not edit the published exports under `docs/models/*/data/` or the workbook pages until integration.
* `docs/models/cricket/sim.js` runs in the browser and the twice-daily schedule job. New parameters must be
  optional with defaults that reproduce today's behaviour.
* Python scripts are split into `# %%` sections. Tests go in `tests/` and run under `python -m unittest`.
* Four cores. One heavy model fit at a time (a fit takes about 14 minutes on three cores). Re-simulation and
  residual work are light. Reuse cached fold fits before refitting.
* Raw market and weather responses are saved verbatim with their fetch time. API keys are never written to disk
  or logs.
* Agents do not commit. The lead reviews and commits.

**The owner's process (December 22), for every cricket model here:**

* The bar is a model that would impress someone who does this for a living. Small details matter.
* Each time a model looks finished, start an agent with no knowledge of the work so far and have it go over the model
  extremely closely for an error or a missing piece.
* Try to fix what it finds, worst first. Keep a change only if it makes the model better on matches it was not fitted
  to; report it either way.
* Then start again with a new agent, zooming in on what now looks worst.

## Wave 1 results (December 11)

| # | Stream | Result | Where |
|---|---|---|---|
| 1 | Harness | `python -m models.intl.backtest`. Baseline reproduced on 136 decided Tests: model 0.706, Elo 0.607, Elo frozen at each cut-off 0.602, coin 0.693 | `models/intl/backtest/` |
| 2 | Market prices | 44 backtest Tests priced (36 decided), all from mid-2025. Scorer: `python -m models.intl.market.score` | `models/intl/market/`, `reports/cricket-test-market-*-2026-12-11.md` |
| 3 | Breaks | 19 tests declared first. Hold: England batting from 2 June 2022; Pakistan spin pitches from 15 October 2024; India turning pitches from February 2021; smaller home edge from 2023. Every rule change and ball change fails. Season steps have fat tails | `reports/cricket-test-breaks-2026-12-11.md` |
| 4 | Conditions | Time lost by ground and shock size by host country fail out of sample on cricket data alone; rain data was not usable (shared quota). Held-out shock sizes beat the published ones. Simulated matches are 10% too short, which is where the missing draws are | `reports/cricket-test-conditions-2026-12-11.md` |
| 5 | Squads | Lineups come from the announced squad. South Africa v England moves from 40.8 / 56.3 to 50.3 / 45.9 | `models/intl/schedule.py` |

## Wave 2 interfaces

Three streams run at once, so each owns its files and they meet at the simulator's inputs.

| Stream | Owns | Must not edit |
|---|---|---|
| 6 Simulator uncertainty | `docs/models/cricket/sim.js`, `models/intl/sim_cli.js`, `models/intl/uncertainty/`, `tests/test_intl_uncertainty.py` | fit, ratings, harness |
| 7 Team strength and home edge | `models/intl/strength/`, `tests/test_intl_strength.py`, additive hooks in `models/intl/backtest/simulate.py` and `__main__.py` | `sim.js`, fit, ratings |
| 8 Memory and breaks | `models/intl/fit.py`, `final_fit.py`, `tune.py`, `ratings.py`, `models/intl/backtest/variants.py` and `fitting.py`, `tests/test_intl_fitopts.py` | `sim.js`, `simulate.py`, the adopted `static/hyper_test.json` |

Simulator options that stream 6 adds and stream 7 uses. All optional; left out, the simulator gives the same
numbers as today for the same seed.

* `shock.L_side` in `sim_params`: 2x2 Cholesky factor, like `L_match`. One draw per side per match, added to the
  match and innings shocks whenever that side bats.
* `opts.teamAdj = {A: [s, w], B: [s, w]}` per match: a fixed shift in the same coordinates as a shock draw
  (scoring axis, wicket axis), added whenever that side bats. It carries the batting side's strength offset
  minus the bowling side's.
* `opts.homeScale` per match: multiplier on the home edge. Default 1.

Machine: four cores, shared. Fits run with `NUMBA_NUM_THREADS=2`. One simulation run at a time per stream.

## Wave 2 results and what was adopted (December 12)

Walk-forward, 153 held-out Tests (136 decided), pre-toss, two-way log loss. Differences are paired, with 95%
bootstrap intervals over matches.

| Forecaster | Two-way | Three-way | Minus Elo |
|---|---|---|---|
| Published until December 2026 | 0.706 | 1.016 | +0.099 [+0.031, +0.168] |
| Adopted build (`adopted:lofo`) | 0.626 | 0.883 | +0.019 [-0.022, +0.061] |
| Elo | 0.607 | | |
| Coin | 0.693 | | |

The adopted build is better than the old one (two-way -0.080 [-0.135, -0.027]; three-way -0.133 [-0.240, -0.045]).
It is not shown to be better or worse than Elo. Against the closing consensus price on 34 decided Tests it is
+0.036 [-0.053, +0.131]; 44 priced Tests cannot separate model, Elo and market.

| Change | Result | Decision |
|---|---|---|
| Unrated bowlers get a real bowling type (`sub_unrated`) | The simulator fault behind most of the gap to Elo | Adopted |
| Shock sizes from held-out residuals, with a batting-side shock (`L_side`) | Part of 0.706 to 0.622 | Adopted, `static/shocks_test.json` |
| Debutant prior for unrated batters | Passed its test on debutants' innings; on match outcomes +0.004 [-0.004, +0.012], no clear difference | Adopted for Tests (`Fmt.debut_prior`) |
| Shorter half-lives, step terms, recent shift, home-edge walk, Huber, team-by-year | None gained | Off |
| Team offsets and home-edge scale (stream 7) | -0.019 [-0.048, +0.008] | Off |
| Calibration by wickets fallen | Worse: +0.006 [+0.000, +0.012] | Removed from `sim.js` |

Stream 10 put these into the published Test build. The ODI build is unchanged. Details and the rebuild commands are
in `reports/cricket-test-integration-2026-12-12.md`.

## Weather (December 12)

The owner asked for weather in the model. The published Test build now takes the time available from the rain at
the ground: the NOAA GFS forecast within 8 days, the ground's rain record otherwise (`models/intl/weather/`).

| Test | Result |
|---|---|
| Rain measured during the match against the host-country curve, 480 Tests | Draw AUC 0.64 against 0.52; draw log loss -0.015 [-0.036, +0.006] |
| Forecast against rain record, 238 Tests since 2021 | Draw log loss -0.003 [-0.018, +0.014] |
| Simulator with the forecast against no weather, 153 held-out Tests | Two-way +0.005 [-0.001, +0.012]; three-way +0.002 [-0.011, +0.015] |

Rain explains draws; the forecast is weak evidence of rain; no test shows a better price. 10 of the 17 backtest
draws went 350 overs or more, which weather cannot find. Details: `reports/cricket-test-weather-2026-12-12.md` and
`reports/cricket-test-weather-forecasts-2026-12-12.md`.

## Prices, earlier folds and an Elo blend (December 20)

Declared in `reports/cricket-test-books-declaration-2026-12-20.md`; results in
`reports/cricket-test-books-2026-12-20.md`, sources in `reports/cricket-odds-sources-2026-12-20.md`.

| 154 held-out Tests, 136 decided (rebuilt) | Two-way | Three-way | Minus Elo, two-way |
|---|---|---|---|
| Model (`adopted:lofo`) | 0.630 | 0.897 | +0.023 [-0.019, +0.065] |
| Blend: half model, half Elo frozen at cut-off | 0.609 | 0.878 | +0.002 [-0.022, +0.026] |
| Elo | 0.607 | | |

* **Prices.** 805 rows on 47 Tests: Kalshi, Polymarket, Pinnacle, Betfair and 21 bookmakers through OddsPapi
  (feeds that copy one another count once). On the 34 decided Tests with a closing price the market scores 0.679;
  the model is +0.029 [-0.058, +0.123] behind it, the blend -0.010 [-0.067, +0.047]. The new books priced the same
  Tests as the old four, so the intervals did not narrow: a 0.03 gap needs about 885 priced Tests for the model,
  350 for the blend.
* **Start times.** Every market's start is checked against ESPN's schedule; prices are read at the earlier of the
  two. One Test's close had been read an hour into play.
* **Sixteen folds and the blend.** Eight earlier folds (cut-offs 2019 to mid-2022) take the walk-forward to 297
  Tests, 258 decided. The declared test passes: half simulator, half Elo frozen at the cut-off beats the simulator
  by 0.016 [-0.031, -0.001] two-way, mostly from 2023 on (2019-22 alone: -0.007 [-0.030, +0.014]), and is level
  with Elo. It is in as `INTL_TEST_ELO_BLEND=0.5` for `models.intl.schedule` (ratings in
  `docs/models/test/data/elo.json`), switched on in the scheduled refresh from 21 December. The ledger keeps the
  simulator's own chances beside the published ones. Early folds with too few grounds had NaN pitch dials; those
  dials are now zero.
* **ODIs.** 82 priced ODIs (Kalshi, Polymarket). The declared benchmark, results-only Elo three hours before the
  start: Elo minus market +0.008 [-0.062, +0.077]; neither beats a coin on 82.
* **Forward record.** `data/markets/ledger.csv` sets the last projection published before each match beside the
  result and the market. 15 played so far.

## Open items for the owner

* The Elo blend is switched on in `.github/workflows/cricket-schedule.yml`, which runs on `main`: it goes live
  when this work is merged. It moves South Africa v England (26 December) from 0.47 to 0.61 for South Africa; draw
  chances do not change. Remove `INTL_TEST_ELO_BLEND` there to publish the simulator alone again.
* Price history is short: every free source reachable from here starts in 2025 or 2026, and the 21 bookmakers
  added on December 20 priced the same 47 Tests. Two archives reach back far enough to measure a 0.03 gap (about
  350 priced Tests for the blend): OddsPortal (closing odds from about 2009; needs `www.oddsportal.com` allowed in
  the environment's network settings, then a browser scrape) and Betfair's historical data (needs a Betfair login
  for the free Basic files; no importer yet).
* The published ratings are stale. The ODI export was fitted on results to November 2, the Test export to
  November 27; the Schedule projections ignore every match since (13 ODIs between Test nations, one Test), which is
  why the ODI projection barely moves within a series. `python -m models.intl.run_all` refits both (it re-runs the
  holdout as well, so allow a few hours on four cores).
* ODIs have no match-level walk-forward, so the ODI model cannot be scored against the 82 priced ODIs. That is the
  next ODI step; OddsPapi's ODI history (25 to 30 counted requests) is worth buying once it exists.
* IPL: the OddsPortal closing-odds file (not in the repo; `python -m models.ipl.market.closing_file PATH`) can
  price IPL 2024 and 2025 for the IPL process forecasts once the IPL walk-forward is rebuilt.
* Cricsheet withholds Afghanistan's men's matches, so no model here can price them (28 of the unmatched ODI
  markets).
* Prediction-market history coarsens: capture Polymarket within two months of a match. Kalshi lists Test innings
  totals (`KXTESTINNINGTOTAL`), a check on the simulator's run distributions that nothing uses yet.
* Weather is in, from NOAA's public archives (no key). Hourly observations there stop on 24 August 2025;
  www.ncei.noaa.gov would extend them and is not on the allowed hosts. The first scheduled run on GitHub with the
  forecast should be checked.
* Home edge: on held-out matches the model gives the home side 54.1% and home sides won 51.7% of 151 Tests with a
  home side. Stream 7's fixes did not clear the noise. It needs more matches or a better idea.
* Draws: on the 36 Tests with a closing consensus price the model gave draws 9.4%, the market 15.7%, and 19.4% were
  drawn. Over all 153 held-out Tests the model's draw rate (12.0%) matches what happened (11.1%).
