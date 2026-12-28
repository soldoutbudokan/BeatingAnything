# The ODI model on matches it had not seen: against Elo, a coin and the market

December 21, 2026. The tests, pass rules and four amendments were written before any forecast was scored:
`reports/cricket-odi-walkforward-declaration-2026-12-21.md`. Code: `models/intl/backtest/odi.py`. Tables and
per-match forecasts: `data/backtest/odi/`.

**Short version**

* On 526 held-out ODIs the model beats a coin: log loss 0.635 against 0.693, -0.058 [-0.091, -0.024].
* It cannot be told from an Elo that sees results only: -0.004 [-0.033, +0.026]. That was the primary test, so it is not
  passed.
* On the 82 priced ODIs it is level with the market: -0.025 [-0.066, +0.016] three hours before the start, and +0.011
  [-0.041, +0.063] on the 61 with a price made after the toss.
* Three changes were tried under rules fixed in advance (a blend with Elo, real bowling types for unrated bowlers,
  larger shocks). None meets its rule, so the published ODI model stays as it is.
* The simulated range for a first innings is too narrow: its 90% range held 84.6% of 495 innings. Shocks sized on
  held-out innings put that right (90.1%) without a clear change to the win chances.

## What was done

* Eight half-year cut-offs, January 2023 to July 2026. At each one the ball-by-ball model was refitted on the
  deliveries before it, with the published settings, and scored on the six months after it.
* 526 ODIs from 9 January 2023 to 19 December 2026: 275 between two full members and 251 with an associate side. Five
  were ties and 59 were shortened by rain; both kinds are kept. Afghanistan's matches are not in Cricsheet.
* Each match was simulated 10,000 times by the published simulator, before the toss and again with the side that batted
  first known. The forecast scored is P(win) plus half P(tie), against 1, 0 or 0.5.
* The model knew the XIs that played, their batting order, and each bowler's overs by phase. It did not know the
  result, the runs or wickets, or any later match.
* Elo sees results only. Its settings, including the first rating of an associate side, were tuned on ODIs from 2008 to
  2022.

## Against Elo and a coin

| Forecast | Log loss | Favourite quoted / won | Best scale |
|---|---|---|---|
| Model, before the toss | 0.635 | 65.9% / 64.9% | 0.84 |
| Model, toss known | 0.634 | 66.3% / 65.8% | 0.83 |
| Elo | 0.639 | 68.0% / 63.9% | 0.70 |
| Elo frozen at each cut-off | 0.648 | 67.8% / 63.7% | 0.65 |
| Half model, half Elo | 0.624 | 66.5% / 63.5% | 0.87 |
| Coin | 0.693 | | |

"Best scale" is the factor on the log odds that would have lost least; below 1 means too sure. Intervals below are 95%,
resampling matches; whole series resampled give the same to within 0.005.

| Difference in log loss | All 526 | Both full members (275) | With an associate (251) |
|---|---|---|---|
| **Model minus Elo (primary)** | -0.004 [-0.033, +0.026] | -0.025 [-0.056, +0.004] | +0.020 [-0.032, +0.072] |
| Model minus coin | -0.058 [-0.091, -0.024] | -0.075 [-0.114, -0.034] | -0.040 [-0.094, +0.018] |
| Elo minus coin | -0.054 [-0.092, -0.014] | -0.049 [-0.098, +0.002] | -0.060 [-0.118, +0.004] |
| Blend minus model | -0.011 [-0.026, +0.004] | +0.005 [-0.011, +0.020] | -0.028 [-0.055, -0.002] |
| Blend minus Elo | -0.015 [-0.030, -0.000] | -0.021 [-0.037, -0.006] | -0.008 [-0.034, +0.017] |
| Model minus Elo frozen at the cut-off | -0.013 [-0.044, +0.017] | -0.031 [-0.062, -0.002] | +0.007 [-0.047, +0.060] |
| Model minus Elo as first declared | -0.014 [-0.039, +0.013] | -0.024 [-0.053, +0.004] | -0.003 [-0.046, +0.043] |

* **The primary test is not passed.** The model beats a coin and cannot be told from Elo.
* By fold, model minus Elo: +0.039, -0.067, -0.006, +0.054, +0.020, +0.020, +0.035, -0.063. The two folds where the
  model's interval lies below zero are the 2023 World Cup's half-year (89 matches) and the last one (107).
* The model leans too hard on sides it knows little about. With an associate on the field its best scale is 0.68;
  between full members it is 1.05.

## Against the market

> Added December 28. This section rests on 82 prices and on forecasts that took the batting order from the match itself.
> With 250 closing prices, and orders from earlier matches for all but the men new to their side, the model is level with
> the price, +0.003 [−0.028, +0.034]; the match's own order alone is worth about 0.016 a match
> ([report](cricket-odi-closing-odds-2026-12-28.md), to be scored again without the exception).

82 of these ODIs have a price from Kalshi, Polymarket or both. The market price is the median over sources with the
margin taken out.

| State | ODIs | Market | Model | Elo | Model minus market | Elo minus market |
|---|---|---|---|---|---|---|
| 24 hours before | 78 | 0.673 | 0.649 | 0.686 | -0.024 [-0.071, +0.020] | +0.012 [-0.057, +0.082] |
| 3 hours before | 82 | 0.676 | 0.651 | 0.688 | -0.025 [-0.066, +0.016] | +0.012 [-0.057, +0.082] |
| 10 minutes before, quoted after the toss | 61 | 0.694 | 0.705 | 0.754 | +0.011 [-0.041, +0.063] | +0.060 [-0.027, +0.145] |
| 10 minutes before, any quote | 82 | 0.674 | 0.645 | 0.688 | -0.028 [-0.073, +0.017] | +0.015 [-0.056, +0.086] |

The model uses its toss-known forecast in the last two rows. No interval excludes zero: on 82 matches the model, Elo,
the market and a coin cannot be told apart. The model also has the real XIs and the overs each man bowled, which the
market did not have in the first two rows. The one row where both sides know the toss and the teams is the third, and
there the model is the one behind, by an amount well inside the noise.

## Favourites, home sides, totals

| Quoted for the favourite | Matches | Model said | Won | Matches | Elo said | Won |
|---|---|---|---|---|---|---|
| 50-60% | 189 | 54.7% | 56.6% | 175 | 55.1% | 54.3% |
| 60-70% | 157 | 64.6% | 66.2% | 144 | 64.7% | 59.7% |
| 70-80% | 109 | 74.6% | 62.4% | 108 | 74.8% | 70.4% |
| 80-90% | 49 | 83.9% | 89.8% | 59 | 85.5% | 74.6% |
| 90-100% | 17 | 93.7% | 88.2% | 35 | 95.3% | 91.4% |

Two readings that carried no pass rule, so they are leads and not findings:

* **Home sides.** The model gave them 57.5% and they won 62.5% of 373: 5.0 points short [0.3, 9.6]. Elo is 3.7 short
  [-1.0, 8.5]. A shift that size is worth about 0.004 in log loss, too little for 526 matches to show.
* **First innings.** The forecast is 8.5 runs low [2.3, 14.4] over 495 innings, from 38 high to 31 low by fold. Its 50%
  range held 44.0% of them and its 90% range 84.6%: too narrow.

## Three other builds

| Build | What changes | Log loss | Minus the base, 95% | 98.3% | First innings inside the 90% / 50% range |
|---|---|---|---|---|---|
| Base | the published settings | 0.6349 | | | 84.6% / 44.0% |
| `odi_sub` | bowlers without a rating get their real bowling type | 0.6321 | -0.0028 [-0.0108, +0.0039] | [-0.0126, +0.0054] | 84.0% / 43.6% |
| `shock` | match and innings shocks sized on the other folds' held-out innings | 0.6317 | -0.0032 [-0.0082, +0.0013] | [-0.0092, +0.0023] | 90.1% / 50.1% |
| `proj` | bowling plans projected from before the cut-off | 0.6290 | -0.0059 [-0.0124, +0.0006] | no rule | 86.1% / 44.0% |

* **Knowing the real bowling plans did not help.** With plans projected as a live forecast would, the loss is no higher.
  So that piece of hindsight is not what lets the model beat a coin.
* **Held-out shocks fix the ranges.** The base's 90% range held 84.6% of innings [81.4, 87.8] and its 50% range 44.0%
  [39.6, 48.5]; both miss their target. With `shock` they hold 90.1% [87.5, 92.6] and 50.1% [45.5, 54.7]. The mean
  quantile loss is the same (17.02 and 17.00 runs). Totals carried no pass rule, so this is a lead. Until it is tested,
  read the ODI page's ranges for a first innings as too narrow.

## The declared rules applied

| Rule: the 95% interval lies below zero on all held-out ODIs | Difference | 95% | 98.3% (three rules) | Outcome |
|---|---|---|---|---|
| Even blend with Elo, minus the model | -0.0109 | [-0.0262, +0.0041] | [-0.0295, +0.0078] | not met |
| `odi_sub` minus the base | -0.0028 | [-0.0108, +0.0039] | [-0.0126, +0.0054] | not met |
| `shock` minus the base | -0.0032 | [-0.0082, +0.0013] | [-0.0092, +0.0023] | not met |

Nothing changes in the published ODI model or its schedule. The blend does better than the model in matches with an
associate side (-0.028 [-0.055, -0.002]) and no better between full members (+0.005 [-0.011, +0.020]). That split was
looked at after the fact. A blend for associate matches alone would need its own declaration and new matches.

## What this does not settle

* **The market.** With 82 priced matches the interval is 0.04 either side. A gap of 0.02 would take about 700 priced
  ODIs to show. Prices for 2023 to 2025 would do more here than any change to the model.
* **Team news.** The model had the real XIs at every state. The market had them only in the 61 post-toss prices, and
  those are the matches where the model is not ahead. A live forecast before the toss guesses the XI.
* **Settings.** Half-life and penalties were chosen in late 2026 on data to 2026. The folds are fresh for results, not
  for those choices.
* **Elo is the bar.** As first declared, its associates started too high; corrected before scoring, it is harder to
  beat. Against the first version the model is -0.014 [-0.039, +0.013], which is no pass either.

## Checks

* A script that shares no code with the repository read Cricsheet's files, the price table and the forecasts. It found
  all 526 outcomes and 495 first-innings totals right, rebuilt Elo to the fifth decimal, and reproduced the losses,
  differences, intervals, favourites table and means above.
* Cricsheet holds 15 more ODIs in the span. None of them had a result.
* An independent reviewer read the code before scoring. What that changed is in the declaration's third amendment.
* `f2025` and `h2023a` were fitted from a cold start and stopped at 600 iterations with the loss still moving by 0.5 or
  less in some 700,000; the other six converged.

## Run it again

```bash
python -m models.intl.backtest.odi fit h2023a --warm none
```

```bash
python -m models.intl.backtest.odi sim h2023a
```

```bash
python -m models.intl.backtest.odi elo h2023a f2023 h2024a f2024 h2025a f2025 h2026a h2026b
```

```bash
python -m models.intl.backtest.odi report h2023a f2023 h2024a f2024 h2025a f2025 h2026a h2026b --also odi_sub,odi_base:proj,odi_base:shock
```

Fit the folds in time order (`f2025` was fitted cold, like `h2023a`; each of the rest starts from the fold before it).
A fold takes about ten minutes to fit and two to simulate on two cores. The other builds:

```bash
python -m models.intl.backtest.odi rate odi_sub h2023a --fmt '{"sub_unrated": true}'
```

```bash
python -m models.intl.backtest.odi sim h2023a --variant odi_sub
```

```bash
python -m models.intl.backtest.odi sim h2023a --name proj --plans projected
```

```bash
python -m models.intl.backtest.odi sim h2023a --name shock --shocks heldout
```
