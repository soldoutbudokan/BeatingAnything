# Test cricket: model against the market (stream 9)

> **Correction, 22 December 2026.** The Test forecasts scored below were simulated with the overs each bowler really bowled, which no
> forecast knows, so the simulator's scores are a little too good: on the 258 decided Tests of 2019 to 2026 its two-way log loss was
> 0.5985 that way and is 0.6073 with bowling plans from earlier Tests. The text below is as first written. See
> [cricket-fresh-eyes-2026-12-22.md](cricket-fresh-eyes-2026-12-22.md).

Written 11 December 2026. Code: `models/intl/market/score.py`. Tests: `tests/test_intl_market_score.py`.

## Declared before the scored run

Everything in this section was written before any model forecast was scored against a price. No setting below
was changed after seeing results.

**Data.** Backtest forecasts from `python -m models.intl.backtest` caches (walk-forward: team offsets and shock
sizes are fitted on earlier data or other folds). Prices from `load_prices(state=None)`: `h24` (24 hours before
the scheduled start) and `close` (at the scheduled start). Only matches every entry simulated are scored.

**Information states.**

* h24 prices are compared with the pre-toss forecast (p_A, p_B, p_draw).
* Close prices are compared with the toss-known forecast (q_*) when the price saw the toss. Kalshi, Pinnacle and
  Betfair record every change, so a quote standing at the start has seen it. A Polymarket price has seen it only
  if its bucket ends within 30 minutes of the start; older Polymarket closes are compared with p_*.
* Known lean toward the model at h24: the backtest's pre-toss forecast uses the XIs that actually played. Those
  are usually named at the toss, after the h24 price. This cannot be removed with the cached simulations.

**Market structures.**

| Structure | Sources | Scored as | Bet as |
|---|---|---|---|
| Three-way (three_binary) | Kalshi from July 2026 and Dec 2025 to Jan 2026, Polymarket | three-way against (pA, pB, pD); two-way against pA / (pA + pB) | contracts on A, B, draw |
| Two sides, no draw | Pinnacle, Betfair | two-way, decided matches only | back A or B; loses on a draw, so valued with the model's P(win) |
| Draw settles half | Kalshi May to July 2026, one Polymarket | P(A) + P(draw)/2 against the outcome 1, 0 or 1/2 (same log loss and Brier formula) | contracts paying 1 on a win and 1/2 on a draw |

**Consensus.** Per match and state: two-way = median of the usable two-way prices; draw = median of the three-way
books' draw prices; three-way = ((1 − d) t, (1 − d)(1 − t), d). At the close only sources that saw the toss are
used when there is one; the consensus is then compared with q_*.

**Elo.** The harness's results-only Elo (`elo_A`), two-way only, the same forecast at both states. It is not bet.

**B. Accuracy.** For each entry, Elo and a coin, on each source's matches and the consensus's: two-way log loss and
Brier (decided matches), three-way log loss and Brier, draw-settles-half log loss. The difference from the market
is the mean per-match log-loss difference with a 95% paired bootstrap interval (10,000 resamples over matches).
Calibration on the consensus matches: logistic recalibration y ~ a + b·logit(p), favourites by quoted chance,
draws quoted against actual.

**B. Information test.** Logistic regression without intercept on log-odds, two-way, decided matches with a
consensus price: market alone, forecaster alone, both. Scored leave one match out (the priced matches fall in four
folds, one holding a single match, so leave one fold out is too coarse). A forecaster adds to the market if the
likelihood-ratio test of adding it has p < 0.05 and the leave-one-out loss of the blend is below the market's
alone with a 95% interval excluding zero. Same the other way.

**C. Betting.**

* One bet per match and state: of the payoffs on offer (A, B, draw, A-or-half, B-or-half), the one with the
  largest edge, at the cheapest venue for that payoff after costs. Edge = model P(payoff) − cost-inclusive price.
* Thresholds: edge > 0, > 0.03 (headline), > 0.06. No other thresholds are tried.
* At h24 every price is bettable with the pre-toss forecast. At the close only prices that saw the toss, with the
  toss-known forecast.
* Costs. Kalshi: ask = mid + half the recorded spread, plus the taker fee 0.07·p·(1 − p) per contract.
  Polymarket: midpoint + 0.005 (the IPL half spread). Pinnacle: 1 / odds as quoted. Betfair: best back price,
  5% commission on net winnings. Prices capped at 0.99. Stake limits are ignored (Pinnacle's is often 125).
* Stakes: flat one unit; quarter Kelly (exact Kelly for the payoff, times 0.25, capped at 5% of the bankroll),
  bets settled in date order.
* Reported: bets, turnover, return on stake with a 95% bootstrap interval over bets, Kelly final bankroll and
  return on turnover with an interval.
* Closing-line value, for bets at the h24 price: CLV = (value of the payoff at the closing consensus, margin
  removed) / price paid − 1; move = closing value − h24 value of the payoff. Positive move: the close went toward
  the model. Headline early signal: mean CLV and mean move at edge > 0.03, with intervals.
* Movement test on every match with a two-way consensus at both states: slope of (logit close − logit h24) on
  (logit model pre-toss − logit h24), with intercept, bootstrap interval over matches. A slope above zero with its
  interval excluding zero means the market moves toward the model. The XI caveat above applies: part of any
  positive slope could be the XIs, which the market learns between h24 and the close.

**D. Power.** n = ((1.96 + 0.84)·sd / δ)², two-sided 5% test, 80% power, with sd the per-match standard deviation
of the log-loss difference seen here (current model, Elo, and Kalshi against Polymarket as a forecaster close to
the market), converted to priced Tests by the share decided. The same for flat-stake return and CLV per bet,
converted by bets per priced Test. Smallest detectable difference at 44, 300 and 500 priced Tests.

**Wording rule.** A difference is called an edge, a loss, better or worse only if its 95% interval excludes zero.

One rule was added after the first run and before writing up: no interval is given on fewer than 10
observations. The first run printed an interval on the two Pinnacle matches at h24, which means nothing. No
threshold, stake rule or test changed.

## Summary

* Entries scored: `baseline:unc_fix_lofo` (fix plus held-out shocks) and `baseline:s7f_offsets_shk` (plus team
  offsets and a home scale), with Elo and a coin. 44 priced Tests at the close (34 decided with a two-way
  consensus), 40 at h24 (31).
* Accuracy. Against the closing consensus, two-way log loss: market 0.677, `unc_fix_lofo` 0.712, `s7f_offsets_shk`
  0.697, Elo 0.664. Every difference from the market has an interval about ±0.10 wide that includes zero. The
  sample cannot tell the model, Elo and the market apart.
* The market itself did poorly here: favourites quoted at 70% won 59%, and its log loss is 0.016 below a coin's
  (interval −0.19 to +0.20). 34 matches do not measure the market well either.
* Information. Neither the model nor the market adds anything the other lacks that 31 to 34 matches can detect
  (likelihood-ratio p 0.35 to 0.97). Left-out blends are worse than either forecaster alone.
* Betting. The model claims an average edge of 12 to 15 points on the bets it picks. Flat-stake return at
  edge > 0.03: +44% [−9%, +105%] (`unc_fix_lofo`, h24) and +9% [−29%, +50%] (`s7f_offsets_shk`, h24). No interval
  excludes zero. The `unc_fix_lofo` figure rests on one draw bet at 6.7 times the stake and one half-draw bet.
* Closing-line value at h24, edge > 0.03: −4.4% [−8.3%, −0.8%] (`unc_fix_lofo`) and −2.9% [−6.3%, +0.1%]
  (`s7f_offsets_shk`). Costs and margin explain about 2 to 2.5 points of it. The fair price of the bets moved
  +0.002 toward the model on average, intervals −0.016 to +0.024: no sign that the close went toward the model.
  For `unc_fix_lofo` the negative CLV is a loss by the declared rule.
* Movement test on all 37 matches: the closing consensus moved toward the model's pre-toss forecast, slope 0.10
  [0.004, 0.17] and 0.11 [0.03, 0.17]; Elo 0.01 [−0.14, 0.20]. It passes the declared test but rests on a few
  matches (0.075 without the most influential one, 0.052 without three), and part of it could be the real XIs
  the backtest forecast already uses.
* Power. Against the closing consensus, a two-way log-loss difference of 0.01 needs about 400 priced Tests for a
  forecaster that disagrees with the market as little as Kalshi and Polymarket disagree with each other, and
  about 7,700 at the current model's disagreement. 44 Tests detect 0.03 at best and 0.13 at the current model's.
  Profit needs thousands of Tests; closing-line value and the move need hundreds.

## Coverage

| State | Source | Priced Tests | Decided | Three-way | Price saw the toss |
|---|---|---|---|---|---|
| close | Kalshi | 34 | 28 | 25 | 34 |
| close | Polymarket | 40 | 33 | 39 | 16 |
| close | Pinnacle | 19 | 15 | 0 | 19 |
| close | Betfair | 23 | 19 | 0 | 23 |
| close | Consensus | 44 | 36 | 36 | 35 |
| h24 | Kalshi | 27 | 21 | 20 | |
| h24 | Polymarket | 32 | 26 | 31 | |
| h24 | Pinnacle | 5 | 2 | 0 | |
| h24 | Betfair | 21 | 18 | 0 | |
| h24 | Consensus | 40 | 33 | 34 | |

24 of the 40 Polymarket closes are more than 30 minutes old and are compared with the pre-toss forecast. Three
matches have only a draw-settles-half price (two Kalshi, one Polymarket), so the two-way consensus covers 41 at
the close and 37 at h24.

## B. Accuracy

Two-way log loss on decided matches. "Minus market" is the mean per-match log-loss difference from that source
(negative: better than the market), 95% paired bootstrap interval.

| State | Source | n | Market | `unc_fix_lofo` minus market | `s7f_offsets_shk` minus market | Elo minus market |
|---|---|---|---|---|---|---|
| close | Consensus | 34 | 0.677 | +0.035 [−0.054, +0.128] | +0.020 [−0.081, +0.130] | −0.013 [−0.079, +0.062] |
| close | Polymarket | 32 | 0.682 | +0.016 [−0.087, +0.124] | −0.006 [−0.109, +0.108] | −0.024 [−0.094, +0.053] |
| close | Kalshi | 20 | 0.581 | +0.023 [−0.056, +0.113] | +0.066 [−0.055, +0.211] | +0.016 [−0.074, +0.119] |
| close | Betfair | 19 | 0.684 | +0.039 [−0.094, +0.175] | +0.048 [−0.087, +0.193] | −0.014 [−0.093, +0.071] |
| close | Pinnacle | 15 | 0.582 | −0.034 [−0.165, +0.100] | −0.026 [−0.162, +0.109] | +0.006 [−0.080, +0.101] |
| h24 | Consensus | 31 | 0.675 | +0.008 [−0.094, +0.116] | +0.003 [−0.103, +0.117] | −0.021 [−0.088, +0.057] |
| h24 | Polymarket | 25 | 0.668 | −0.005 [−0.123, +0.122] | −0.005 [−0.117, +0.119] | −0.042 [−0.117, +0.046] |
| h24 | Kalshi | 15 | 0.653 | −0.031 [−0.103, +0.045] | +0.010 [−0.109, +0.150] | +0.028 [−0.070, +0.145] |
| h24 | Betfair | 18 | 0.673 | +0.043 [−0.108, +0.201] | +0.073 [−0.083, +0.233] | −0.020 [−0.103, +0.062] |
| h24 | Pinnacle | 2 | 0.221 | −0.064 | −0.057 | −0.083 |

Two-way Brier, consensus: close market 0.235, `unc_fix_lofo` 0.242, `s7f_offsets_shk` 0.233, Elo 0.230, coin 0.250;
h24 0.231, 0.233, 0.228, 0.224.

Three-way log loss (Elo has no draw):

| State | Source | n | Market | `unc_fix_lofo` minus market | `s7f_offsets_shk` minus market |
|---|---|---|---|---|---|
| close | Consensus | 36 | 1.041 | +0.030 [−0.063, +0.135] | +0.033 [−0.102, +0.184] |
| close | Polymarket | 39 | 1.021 | −0.005 [−0.105, +0.102] | −0.014 [−0.140, +0.133] |
| close | Kalshi | 25 | 0.932 | −0.029 [−0.118, +0.061] | +0.000 [−0.123, +0.131] |
| h24 | Consensus | 34 | 0.966 | −0.029 [−0.122, +0.073] | −0.040 [−0.141, +0.073] |
| h24 | Polymarket | 31 | 0.981 | −0.018 [−0.123, +0.097] | −0.028 [−0.134, +0.094] |
| h24 | Kalshi | 20 | 1.038 | −0.064 [−0.139, +0.013] | −0.039 [−0.150, +0.085] |

Draw settles half (Kalshi, outcome 1, 0 or 1/2): close, 9 matches, market 0.732, `unc_fix_lofo` 0.764,
`s7f_offsets_shk` 0.735; h24, 7 matches, 0.827, 0.899, 0.935. Too few for intervals.

None of these differences is better or worse by the declared rule.

### Calibration (consensus, decided matches)

| State | Forecaster | n | Slope b (se) | Favourite quoted | Favourite won | Draw quoted | Draw actual |
|---|---|---|---|---|---|---|---|
| close | Market | 34 | 0.42 (0.34) | 70.2% | 58.8% | 15.7% | 19.4% |
| close | `unc_fix_lofo` | 34 | 0.32 (0.29) | 73.2% | 64.7% | 8.9% | 19.4% |
| close | `s7f_offsets_shk` | 34 | 0.37 (0.28) | 74.1% | 61.8% | 7.8% | 19.4% |
| close | Elo | 34 | 0.57 (0.42) | 72.5% | 58.8% | | |
| h24 | Market | 31 | 0.36 (0.36) | 69.2% | 61.3% | 15.0% | 17.6% |
| h24 | `unc_fix_lofo` | 31 | 0.37 (0.30) | 72.1% | 61.3% | 9.3% | 17.6% |
| h24 | `s7f_offsets_shk` | 31 | 0.38 (0.29) | 73.7% | 58.1% | 7.9% | 17.6% |
| h24 | Elo | 31 | 0.49 (0.42) | 72.5% | 61.3% | | |

Slope 1 is calibrated, below 1 too sure. All forecasters, the market included, were too sure on these matches,
each by about two standard errors or less. On draws the model quotes about half what the market does (8 to 9%
against 15 to 16%), and the market is nearer the outcome (18 to 19% drawn). Of all 153 backtest Tests, 11% were
drawn; the priced ones, mostly 2026, had more.

### Information test (two-way consensus, decided matches, leave one match out)

| State | Forecaster | n | Coef. market (se) | Coef. forecaster (se) | p, forecaster adds | p, market adds | LOO blend minus market | LOO blend minus forecaster |
|---|---|---|---|---|---|---|---|---|
| close | `unc_fix_lofo` | 34 | 0.53 (0.74) | −0.02 (0.65) | 0.97 | 0.47 | +0.035 [+0.018, +0.055] | +0.025 [−0.019, +0.076] |
| close | `s7f_offsets_shk` | 34 | 0.17 (0.70) | 0.31 (0.59) | 0.60 | 0.81 | +0.035 [−0.005, +0.083] | +0.031 [+0.013, +0.051] |
| close | Elo | 34 | −0.01 (0.71) | 0.55 (0.71) | 0.43 | 0.99 | +0.023 [−0.028, +0.082] | +0.036 [+0.018, +0.058] |
| h24 | `unc_fix_lofo` | 31 | 0.10 (0.70) | 0.40 (0.60) | 0.50 | 0.89 | +0.034 [−0.015, +0.099] | +0.054 [+0.016, +0.102] |
| h24 | `s7f_offsets_shk` | 31 | −0.06 (0.71) | 0.53 (0.58) | 0.35 | 0.93 | +0.026 [−0.038, +0.101] | +0.045 [+0.021, +0.075] |
| h24 | Elo | 31 | −0.25 (0.78) | 0.79 (0.75) | 0.29 | 0.75 | +0.018 [−0.058, +0.110] | +0.047 [+0.009, +0.092] |

Market and model log-odds are strongly correlated, so with 31 to 34 matches the two coefficients cannot be
separated (standard errors 0.6 to 0.8). Neither forecaster adds to the other by the declared test. The blend's
left-out loss is worse than either alone: a two-term fit on this many matches costs more than it gains.

## C. Betting

Headline threshold, edge > 0.03. Returns per unit staked, after costs, 95% bootstrap over bets.

| State | Entry | Bets | Won | Mean price | Mean edge | Flat profit (units) | Flat return | Kelly turnover | Kelly bankroll | Kelly return on turnover |
|---|---|---|---|---|---|---|---|---|---|---|
| h24 | `unc_fix_lofo` | 32 | 19 | 0.464 | 0.116 | +14.1 | +44% [−9%, +105%] | 1.52 | 1.34 | +26% [−17%, +71%] |
| h24 | `s7f_offsets_shk` | 35 | 19 | 0.493 | 0.130 | +3.3 | +9% [−29%, +50%] | 1.75 | 1.06 | +7% [−30%, +46%] |
| close | `unc_fix_lofo` | 27 | 15 | 0.445 | 0.129 | +11.3 | +42% [−20%, +116%] | 1.23 | 1.33 | +30% [−21%, +83%] |
| close | `s7f_offsets_shk` | 28 | 15 | 0.451 | 0.152 | +5.1 | +18% [−29%, +69%] | 1.50 | 1.18 | +16% [−29%, +65%] |

Kelly turnover and bankroll are in units of the starting bankroll.

The declared grid:

| State | Entry | Edge > 0 | Edge > 0.03 | Edge > 0.06 |
|---|---|---|---|---|
| h24 | `unc_fix_lofo` | 38 bets, +27% [−21%, +80%] | 32, +44% [−9%, +105%] | 24, +7% [−40%, +57%] |
| h24 | `s7f_offsets_shk` | 40, +9% [−27%, +48%] | 35, +9% [−29%, +50%] | 30, +6% [−37%, +51%] |
| close | `unc_fix_lofo` | 33, +34% [−20%, +99%] | 27, +42% [−20%, +116%] | 19, +15% [−43%, +82%] |
| close | `s7f_offsets_shk` | 32, +11% [−31%, +57%] | 28, +18% [−29%, +69%] | 26, +16% [−33%, +69%] |

No interval excludes zero. Most bets are on a side (A or B), at Polymarket and Kalshi; the model rarely backs
the draw, which it underprices. At h24 with edge > 0.03, `unc_fix_lofo` made one draw bet (returned 6.7 times
the stake) and one half-draw bet (2.4 times); without those two its flat return is about +17%. The mean edge the
model claims, 12 to 15 points per bet, is far beyond what its log loss supports: it disagrees with the market
much more than its accuracy justifies.

### Closing-line value (bets at the h24 price)

| Entry | Edge > | Bets with a close | CLV | Costs and margin at h24 | Move toward model | Share moved toward |
|---|---|---|---|---|---|---|
| `unc_fix_lofo` | 0 | 33 | −4.8% [−8.5%, −1.2%] | | −0.000 [−0.016, +0.018] | 47% |
| `unc_fix_lofo` | 0.03 | 27 | −4.4% [−8.3%, −0.8%] | −2.3% | +0.002 [−0.016, +0.024] | 50% |
| `unc_fix_lofo` | 0.06 | 20 | −6.5% [−11.1%, −2.4%] | | −0.014 [−0.029, +0.001] | 42% |
| `s7f_offsets_shk` | 0 | 35 | −3.1% [−6.4%, −0.1%] | | +0.005 [−0.010, +0.022] | 56% |
| `s7f_offsets_shk` | 0.03 | 31 | −2.9% [−6.3%, +0.1%] | −2.0% | +0.002 [−0.011, +0.014] | 57% |
| `s7f_offsets_shk` | 0.06 | 26 | −3.0% [−6.9%, +0.4%] | | −0.002 [−0.015, +0.011] | 52% |

CLV = closing fair value of the payoff / price paid − 1. "Costs and margin" is h24 fair value / price paid − 1 on
the same bets (diagnostic, computed after the run). If the close had not moved, CLV would equal it. The move is
in probability points. At the h24 price the bets lost value to the close: for `unc_fix_lofo` the interval
excludes zero at every threshold, so this is a loss by the declared rule. About half of it is costs; the rest is
noise around no movement.

### Movement test (all matches with a two-way consensus at both states)

| Forecaster | n | Slope | 95% interval | Same direction |
|---|---|---|---|---|
| `unc_fix_lofo` | 37 | 0.102 | [0.004, 0.173] | 54% |
| `s7f_offsets_shk` | 37 | 0.108 | [0.028, 0.174] | 54% |
| Elo | 37 | 0.010 | [−0.144, 0.201] | 49% |

The closing consensus moved toward the model's pre-toss forecast by about a tenth of the gap. This passes the
declared test. Three cautions, from a check run after the result:

* It rests on a few matches. Zimbabwe v Bangladesh (June 2026: model 0.64 against 0.29 at h24, close 0.37) alone
  carries a quarter of it. Without the most influential match the slope is 0.075; without the three most, 0.052.
* The backtest's pre-toss forecast uses the XIs that played. The market learns them between h24 and the close.
  Part or all of the slope could be that, not skill.
* The bets themselves show no move toward the model.

## D. Power

Priced Tests needed for a two-sided 5% test to find a difference with 80% power, at the per-observation spread
seen here. "Detectable at N" is the smallest difference found 80% of the time with N priced Tests.

| Question | Spread per observation | δ = small | δ = medium | δ = large | Detectable at 44 | at 300 | at 500 |
|---|---|---|---|---|---|---|---|
| Log loss v close, forecaster as close to the market as Kalshi is to Polymarket | 0.064 | 0.01: 418 | 0.02: 105 | 0.03: 47 | 0.031 | 0.012 | 0.009 |
| Log loss v close, Elo's disagreement with the market | 0.215 | 0.01: 4,685 | 0.02: 1,171 | 0.03: 522 | 0.103 | 0.040 | 0.031 |
| Log loss v close, `unc_fix_lofo`'s disagreement | 0.275 | 0.01: 7,700 | 0.02: 1,926 | 0.03: 857 | 0.132 | 0.051 | 0.039 |
| Log loss v close, `s7f_offsets_shk`'s disagreement | 0.321 | 0.01: 10,451 | 0.02: 2,613 | 0.03: 1,162 | 0.154 | 0.059 | 0.046 |
| Flat return, h24 bets, `s7f_offsets_shk` (0.88 bets a Test) | 1.23 | 5%: 5,405 | 10%: 1,352 | 20%: 338 | 55% | 21% | 16% |
| Flat return, h24 bets, `unc_fix_lofo` (0.80 bets a Test) | 1.69 | 5%: 11,205 | 10%: 2,801 | 20%: 701 | 80% | 31% | 24% |
| CLV, h24 bets, `s7f_offsets_shk` (0.78 a Test) | 0.093 | 1%: 872 | 2%: 218 | 3%: 98 | 4.5% | 1.7% | 1.3% |
| Move toward model, h24 bets, `s7f_offsets_shk` (0.75 a Test) | 0.036 | 0.005: 543 | 0.01: 136 | 0.02: 35 | 0.018 | 0.007 | 0.005 |

Log-loss rows count all priced Tests, of which 77% were decided here. The spread of the log-loss difference
grows with how much the forecaster disagrees with the market. A model that is truly 0.01 better than the market
probably disagrees with it less than the current model does, so the answer for "0.01 better" lies between the
first row (about 400 Tests) and the third (about 7,700); a model that disagrees like Elo needs about 4,700.

What that means:

* 44 Tests (a year and a half of free prices): can show a gap of 0.10 to 0.15 at the current
  model's disagreement, 0.03 for a forecaster near the market. They can show closing-line value of about 4 to 5
  points and a move toward the model of about 2 points. They cannot show profit unless the return is above 50%.
* A paid archive of 300 to 500 priced Tests: detects 0.04 to 0.06 log loss at the current model's
  disagreement, about 0.01 for a near-market forecaster; closing-line value of 1.3 to 1.7 points; a move of
  0.5 to 0.7 points. Profit of 5 to 10% still needs thousands of Tests (more than exist).
* So the archive buys a real accuracy comparison and a closing-line test. It does not buy a profit test. The
  closing line is the measure to watch.

## What this sample cannot show

* Whether the model is better or worse than the market. Every accuracy difference has an interval of about ±0.10.
* Whether the market is well calibrated on Tests. On these matches it was too sure (slope 0.42 ± 0.34), but that
  is within two standard errors of 1.
* Whether betting the model makes money. Returns range from −40% to +116% inside their intervals.
* Whether the positive movement slope is skill, the backtest's knowledge of the real XIs, or a few matches.
* Anything about 2023 and 2024: no prices exist.
* Whether the costs are right for thin 2025 Polymarket books (a half spread of 0.5 cents is assumed) or for
  stakes above Pinnacle's limit (often 125).

## Commands

```
python -m models.intl.market.score baseline:unc_fix_lofo baseline:s7f_offsets_shk
python -m models.intl.market.score VARIANT[:SIM] [...] [--prices PATH] [--out DIR] [--boot N]
python -m unittest tests.test_intl_market_score -v
```

The scorer reads cached simulations only (no simulation, no network) and takes a few seconds. Tables go to
`data/processed/intl/market_score/<entries>/` (gitignored): `coverage`, `accuracy`, `calibration`,
`calibration_bins`, `information`, `betting`, `bets` (ledger), `bet_mix`, `movement`, `power`, `prices`
(oriented prices and consensus) as csv, plus `meta.json` with the settings. For a new variant, run the same
command with its entry name; the thresholds and rules above stay fixed.
