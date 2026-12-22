# The ODI model on 2019 to 2022: is its range too narrow, and do wider shocks mend it?

December 22, 2026. Declared before any fold was fitted, amended twice before anything was forecast:
`reports/cricket-odi-walkforward-2019-2022-declaration-2026-12-21.md`. The first run, on 2023 to 2026:
`reports/cricket-odi-walkforward-2026-12-21.md`. Code: `models/intl/backtest/odi_early.py`. Forecasts and results:
`data/backtest/odi/forecasts_2019_2022.csv`, `results_2019_2022.json`.

**Short version**

* **The narrow range did not come back.** The model's 90% range held 89.0% [85.0, 92.5] of the 354 full first innings of 2019 to
  2022. On 2023 to 2026 it held 84.6% [81.4, 87.8]. The declared rule needed the new ODIs to show the fault on their own, so
  the wider shocks are not adopted.
* **Averaging with Elo helps when an associate side plays: confirmed.** Log loss falls by 0.047, with a 98.3% interval of
  0.007 to 0.084, on 137 ODIs. It is now an option for the schedule.
* **Home edge and low totals: not confirmed.** Home sides won 4.2 points more often than quoted [-2.0, +10.6]. The forecast
  first innings was 2.8 runs high; the lead said low.
* **The model is good between full members and poor between associates.** That is a look after the fact, not a declared test. In
  313 decided ODIs between two associates its log loss is 0.701, worse than a coin's 0.693.

## What was done

* Eight half-year cut-offs from January 2019 to July 2022. At each one the model was refitted on the deliveries before
  it, with the first run's code and settings, and scored on the six months after it: 371 ODIs no fold had forecast,
  137 of them with an associate side.
* Two builds. The base sizes its match and innings shocks as published, on innings the model was fitted on. `shock` sizes
  them on the held-out innings of the first run (2023 to 2026).
* Elo is tuned on ODIs from 2008 to 2018 for these matches.

## The range of a first innings

| Share of full first innings inside the range | 2019 to 2022 (354) | 2023 to 2026 (495) | Both (849) |
|---|---|---|---|
| 90% range, base | 89.0% [85.0, 92.5] | 84.6% [81.4, 87.8] | 86.5% [83.9, 88.9] |
| 90% range, wider shocks | 92.7% [89.2, 95.6] | 90.1% [87.5, 92.6] | 91.2% [89.1, 93.2] |
| 50% range, base | 45.8% [40.6, 51.0] | 44.0% [39.6, 48.5] | 44.8% [41.4, 48.1] |
| 50% range, wider shocks | 52.8% [47.5, 58.0] | 50.1% [45.5, 54.7] | 51.2% [47.8, 54.7] |
| Interval score, wider minus base (lower is better) | +1.2 [-7.2, +8.6] | -4.9 [-11.7, +1.8] | -2.3 [-7.7, +2.7] |

Intervals resample whole series. On the new ODIs the base's range is right or nearly so, and the wider one gains nothing. Put
the two runs together and the base is too narrow (86.5%, wholly below 90%) while the wider shocks' interval includes 90%. That is
not the declared test, and the first run, which raised the question, supplies most of it. Whether something changed in 2023 or
the first run was partly bad luck, these matches cannot say.

## The leads from the first run

| Lead | 2019 to 2022 | Interval that decides | 2023 to 2026 (95%) | Result |
|---|---|---|---|---|
| R3: with an associate, blend minus model, log loss | -0.047 (137) | -0.084 to -0.007 (98.3%) | -0.028 [-0.055, -0.002] (251) | confirmed |
| R4: home side won minus quoted | +4.2 points (296) | -2.0 to +10.6 (98.3%) | +5.0 points [+0.3, +9.6] (373) | not confirmed |
| R5: first innings, forecast minus actual, runs | +2.8 (354) | -9.0 to +14.5 (98.3%, eight half-years) | -8.5 [-18.7, +1.7] (495) | not confirmed |

The home edge has the same sign and nearly the same size in both runs; together it is +4.7 points [+1.2, +8.2] on 669 ODIs.
The declared test asked the new ODIs alone, at 98.3%, and they are too few to settle four points either way.

## Win chances on both runs together

| Difference in log loss | 2019 to 2022 (371) | 2023 to 2026 (526) | Both (897) |
|---|---|---|---|
| Model minus coin | -0.069 [-0.106, -0.030] | -0.058 [-0.091, -0.024] | -0.063 [-0.088, -0.037] |
| Model minus Elo | +0.023 [-0.009, +0.053] | -0.004 [-0.033, +0.026] | +0.007 [-0.014, +0.028] |
| Even blend minus model | -0.023 [-0.039, -0.008] | -0.011 [-0.026, +0.004] | -0.016 [-0.027, -0.005] |
| Even blend minus Elo | -0.000 [-0.016, +0.015] | -0.015 [-0.030, -0.000] | -0.009 [-0.020, +0.002] |
| Wider shocks minus base | -0.0024 [-0.0071, +0.0018] | -0.0032 [-0.0082, +0.0013] | -0.0029 [-0.0064, +0.0004] |

Log loss on both runs: model 0.630, Elo 0.623, blend 0.614, coin 0.693. These rows are context, as declared.

**Where the model goes wrong** (looked at after the tests, decided ODIs of both runs):

| Sides | ODIs | Model | Elo | Blend | Slope of the model | Slope of Elo | The model's favourite (row 2: the full member): said, won |
|---|---|---|---|---|---|---|---|
| Two full members | 505 | 0.608 | 0.620 | 0.606 | 1.08 ± 0.13 | 0.77 ± 0.10 | 65.4%, 68.3% |
| One of each | 69 | 0.442 | 0.499 | 0.429 | 1.31 ± 0.32 | 0.59 ± 0.12 | 72.8%, 78.3% |
| Two associates | 313 | 0.701 | 0.647 | 0.661 | 0.42 ± 0.15 | 0.95 ± 0.19 | 63.6%, 56.5% |

A slope of 1 means the chances are as spread as the results warrant; near 0 means they say little. Between full members the
model is sound, and the blend adds 0.002 to it. Between associates its favourites hardly go with the winners: it gave Papua
New Guinea 45% a match on average, and they won 18%. Nearly half the associates' places in these sides went to men with fewer
than fifteen ODIs, and the model reads nothing else on them. By then 93% of the men in associate sides had T20 matches on
record. Using those is the next thing to build.

## The declared rules applied

* **R1: no.** The base's 95% interval reaches 92.5%.
* **R2: fails,** because part a is R1. Parts b, c and d hold (92.7% [89.2, 95.6]; upper limit +0.0004 against +0.003; interval
  score not worse). The wider shocks stay out of the published ODI model.
* **R3: yes.** The schedule gets the blend as an option for ODIs with an associate side (`INTL_ODI_ELO_BLEND`).
* **R4 and R5: no.** Nothing changes.

## What this does not settle

* The 2019 to 2022 block includes the empty calendar of 2020 (43 ODIs in the year).
* The real batting order and the overs each man bowled go into every forecast here, as in the first run.
* All 897 ODIs have now been used. A change to the ODI model can still be scored on them walk-forward, but each further try on
  the same matches weakens the evidence, so tries have to be counted.
* No prices exist for these years, so nothing here says how the model does against a market.

## Checks

* A second reader went over the declaration and the code before any fold was simulated; the changes are in the two amendments.
* Separate code, written before the results, recomputed every number above from the forecast file and Cricsheet's results: sides,
  winners and totals agree on all 371 ODIs, its own Elo matches to five decimals, and each interval to within what resampling
  allows.
* Every fold's fit converged. `h2019a` shows one iteration in the results file because it was restarted from its own solution,
  which took 649.

## Run it again

```bash
python -m models.intl.backtest.odi fit h2019a --maxiter 800
```

```bash
python -m models.intl.backtest.odi sim h2019a
```

```bash
python -m models.intl.backtest.odi sim h2019a --name shock --shocks heldout
```

The same for `f2019`, `h2020a`, `f2020`, `h2021a`, `f2021`, `h2022a` and `f2022`, fitting in that order. Then, with the first
run's folds in place:

```bash
python -m models.intl.backtest.odi_early
```
