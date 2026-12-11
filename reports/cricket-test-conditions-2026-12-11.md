# Test cricket: time and conditions by ground (stream 4)

December 11, 2026.

## Declared tests (written before any of them was run)

**Q1 Time.** Walk-forward by calendar year, 2015 to 2026: each year's Tests are scored with curves fitted on Tests
from 2010 to the end of the year before. Models: M0 the published by-country curve (k = 40 toward pooled), M1 pooled,
M2 country then ground, M3 country then country x month, M4 country then ground then ground x month, and M0 and M4
tilted by a rain index. Shrinkage constants for the new levels are chosen by leave-one-year-out on the training years
only. Score: log-likelihood of the overs available per match (draw: the 10-over bin it ended in; result: at least
the overs it lasted) and the log loss of a time-only draw chance. Pass: mean gain in overs log-likelihood over M0
above twice its standard error, better in more than half the years, and draw log loss not worse.
Also: on the 153 walk-forward Tests, compare the simulator's quoted draw rate with the time-only draw rate from
the same country curve. If the time-only rate is near the actual 11% while the simulator quotes 5%, the shortfall
is in how simulated matches use their time, not in the time curve.

**Q1b Time, recency (declared after the first Q1 run, before running it).** Drawn Tests since 2023 ran out of
time at fewer overs (median 382) than in 2010-14 (414), so over rates may have fallen. M5 (country curve) and M6
(pooled curve) with match weights 0.5^(age / H), H in {2, 4, 8, unweighted}, H picked by forward chaining over the
three training years before each test year. Same pass rule as Q1.

**Q2 Shock size.** On held-out residuals (eight folds), shock sizes by host country (match, batting side, innings;
scoring and wicket axes) shrunk toward the pooled sizes, against one pooled size. Leave-one-fold-out: sizes fitted
on seven folds, Gaussian log-likelihood of the left-out fold's innings residuals. Pass: total gain above twice its
standard error over matches and positive in at least six of eight folds. Ground level is tried only if country
passes.

**Q3 Shock shape.** Standardised match-level and innings-level residuals from the held-out folds: skewness and
excess kurtosis against the same statistics simulated under the fitted normal model (same match sizes). Not normal
if outside the 95% band of the simulation. If not normal, a two-scale normal mixture or Student-t is scored
leave-one-fold-out against the normal.

**Q4 Forecasts.** Describe what a forecast feed would change for the Wanderers Test from 2026-12-17, with numbers
where data allow; no pass/fail.

## Weather data

Open-Meteo was not usable today. One 10-day archive request for Johannesburg succeeded at about 20:05 UTC. The
next, a 27-year daily series for the same point, was reset mid-transfer; from then on both hosts answered "Daily
API request limit exceeded" (429) or reset the connection. The proxy's address is shared, so the daily quota was
probably spent before this work began. The probes are logged in `data/raw/weather/probe/`.

Everything below therefore uses cricket data only. The rain test in Q1 uses a cricket rain gauge instead: the share
of ODIs at the same ground and month that were cut short by rain (reduced or no result), before the cut-off,
shrunk toward country-month, country and pooled (k = 5 each). The fetcher (`weather.py`, cache-first, back-off,
every response saved verbatim with its URL and fetch time) and the ERA5 climatology builder
(`tables.climatology`, years before the forecast date only) are written and tested on synthetic data, but have not
run on real weather.

## Q1. Time: overs available by ground and month

**Data.** 480 Tests from 2015 to 2026 scored, each year with curves fitted on Tests from 2010 to the year before.

**Result.** Mean log-likelihood of overs available per match, change against the published by-country curve
(M0), with its standard error and the number of the 12 years it was better. Draw log loss is the time-only draw
chance.

| Model | Overs log-lik vs M0 | Years better | Draw log loss vs M0 |
|---|---|---|---|
| M1 pooled, one curve | +0.020 (SE 0.010) | 10 | -0.004 (SE 0.002) |
| M2 country, then ground | 0.000 | - | 0.000 |
| M3 country, then country x month | -0.001 (0.002) | 1 | -0.001 (0.001) |
| M4 country, ground, ground x month | -0.001 (0.003) | 2 | 0.000 (0.001) |
| M0 + ODI rain index | -0.002 (0.003) | 6 | -0.003 (0.002) |
| M4 + ODI rain index | -0.003 (0.005) | 7 | -0.003 (0.002) |
| M5 country, recency-weighted (Q1b) | +0.008 (0.008) | 10 | -0.003 (0.001) |
| M6 pooled, recency-weighted (Q1b) | +0.019 (0.011) | 10 | -0.005 (0.002) |

* Ground: leave-one-year-out on the training years chose no ground level in every one of the 12 years. M2 is
  therefore identical to M0.
* Ground x month: chosen (k = 5 to 15) in 2016-21 only, then dropped. It never beat M0.
* Rain index: in sample the slope is positive every year from 2016 (0.15 to 0.33 per unit logit of the ODI rain
  share: wetter ground-months lose more time), but it does not improve the held-out overs likelihood.
* A single pooled curve did better than the by-country curves in 10 of 12 years, by 1.9 standard errors. That just
  misses the declared bar. Recency weighting adds nothing beyond it.

**Verdict.** Fail for ground and month. Fail for the cricket-based rain index. The country split itself has no
support out of sample; a pooled curve is at least as good. Weather climatology from ERA5 was not tested.

**Is the draw shortfall about time?** No. On the 153 walk-forward Tests:

* The published country curve, combined with the overs these same Tests actually needed for a result (Kaplan-Meier
  with draws censored), gives a time-only draw rate of 11.0%. The actual rate is 11.1%. The time curve is right on
  average.
* The simulator quotes 5.4%. Its simulated matches are too short: 257 overs on average against 284 actual (-10%);
  on Tests that reached a result, 254 against 275. It also makes 956 runs a match against 1,017.
* Shortening the real overs-needed by 9% lowers the time-only draw rate to 9.0%. So match length explains about
  2 of the 5.7 points. The rest fits a spread of match lengths that is too narrow: sizing the shocks on held-out
  data alone lifts the simulator to 7.2%.
* A caution: held-out drawn Tests ran out of time at fewer overs (median 382 since 2023, 414 in 2010-14), and the
  held-out curve puts more weight below 410 overs than the fitted one. With 17 draws this is noisy, and the
  recency-weighted curves did not score better.

Fix the draw rate in the simulator's play (stream 6/8: innings that end too soon, shocks too small), not in the
time curve.

## Q2. Shock size by host country

**Data.** 153 held-out Tests, 567 innings, eight folds, six months after each cut-off.

Pooled held-out sizes (SD, log-odds, scoring / wicket): match 0.095 / 0.123, batting side 0.093 / 0.225, innings
0.172 / 0.022. Published in-sample: match 0.057 / 0.024, innings 0.134 / 0.078, no side shock.

By-country raw sizes range widely (match scoring 0.02 for Australia to 0.16 for Zimbabwe; side wicket 0.00 for
South Africa to 0.41 for India) on 8 to 26 matches each.

**Result.** Leave-one-fold-out Gaussian log-likelihood of the innings residuals, total over 153 matches:

| Against pooled held-out sizes | Total | SE | Folds better |
|---|---|---|---|
| Country sizes, shrunk (k picked on the other folds) | -0.8 | 2.1 | 4 of 8 |
| Country sizes, light shrinkage (k = 15) | -3.2 | 5.2 | 2 of 8 |
| Published in-sample sizes | -96.1 | 19.9 | 1 of 8 |
| No shocks | -469.9 | 62.5 | 0 of 8 |

The inner tuning chose heavy shrinkage (k = 40 or 120 matches) in every fold.

**Verdict.** Fail. Shock sizes do not differ by host country by more than noise. The ground level was not tried,
as declared. The pooled held-out sizes beat the published in-sample sizes by 96 log-likelihood units (4.8 SE),
which confirms the plan's fault 1. A maximum-likelihood rescaling of all shock variances (x1.27) gained +3.6
(SE 4.1): the moment estimates are adequate.

## Q3. Shock shape

**Result.** Skewness and excess kurtosis of standardised residuals, against 400 simulations of the fitted normal
model on the same matches:

| | Observed | Normal 95% band |
|---|---|---|
| Match level, scoring: skew / kurtosis | +0.35 / +0.43 | [-0.33, +0.40] / [-0.65, +0.85] |
| Match level, wicket: skew / kurtosis | +0.38 / +0.33 | [-0.35, +0.39] / [-0.61, +0.74] |
| Innings level, scoring: skew / kurtosis | +0.74 / +2.07 | [-0.18, +0.19] / [-0.33, +0.46] |
| Innings level, wicket: skew / kurtosis | +0.53 / +0.69 | [-0.19, +0.18] / [-0.34, +0.38] |

* Match level: inside the band. The largest match residual is 4.1 SD (Bay Oval); 2.6% of matches exceed 2.5 SD
  on scoring against 1.2% expected. Mild right skew, not significant.
* Innings level: clearly not normal. Innings run high more often than a normal allows (big innings), and wicket
  residuals are skewed toward collapses.

Alternatives, scored leave one fold out against the normal:

| | Gain | SE | Folds better |
|---|---|---|---|
| Match-level scale mixture of all shocks (about 13% of matches with shocks 2.3x larger) | +15.1 | 8.6 | 6 of 8 |
| Match-level scale mixture of the match shock only | +1.1 | 1.6 | 6 of 8 |
| Skewed two-component innings shock | +5.9 | 9.0 | 5 of 8 |

The scale-mixture parameters are stable across folds (share 0.12 to 0.14, scale 2.1 to 2.5). The innings mixture's
parameters are not. A Student-t, the other declared option, was not run.

**Verdict.** Match shocks: normal is adequate. Innings: not normal, but none of the simple alternatives passed
(the best is 1.75 SE). The "some matches are wild" scale mixture is the candidate to retest when more held-out
Tests exist. Do not ship it now.

## Q4. A rain forecast for South Africa v England, Wanderers, from 2026-12-17

No forecast could be fetched (forecast host over its daily limit). What the data do show:

* The Wanderers has hosted 20 Tests since 2003, one drawn (December 2013, 435 overs). Since 2010 its Tests
  lasted 186 to 435 overs.
* ODI rain index for the Wanderers in December: 0.27 of matches cut short, against 0.23 for South Africa in
  December and 0.15 for all ODIs (8 Wanderers ODIs in December or January, 2 cut short).
* Published South Africa curve: overs available 402 / 414 / 426 at the 10th / 25th / 50th percentile.
* Time-only draw chance, with the overs a result needed in Tests since 2023: 9.4% on the country curve. If the
  overs available were known: 4.8% at 430 or more, 8.8% at 400, 11.5% at 385, 26% at 340 (a day lost), 45% at
  295, 64% at 250 (two days lost).

So a forecast matters only when it moves the overs available below about 400. A dry forecast barely changes the
draw chance (9% to 5%); a forecast of a lost day moves it to about 26%. Those are time-only numbers; the simulator's
own draw rate is too low (Q1), so the same change through the simulator would be smaller until that is fixed.

What cannot be shown without an archive of past forecasts:

* Forecast skill. ERA5 actual rain on match days (once fetched) gives the most a perfect forecast could be worth,
  and the climatology gives the no-skill baseline. A real 1-to-5-day forecast lies between, and where depends on
  its skill at this ground. The forecast host keeps no history reachable from here; an archive must be built by
  saving every fetched forecast from now on (`weather.py forecast <point>` saves each response with its time).
* The mapping from rain to overs lost. It is to be learned from ERA5 actual rain on past match days (allowed, as
  training only), which needs the archive. Until then, a forecast feed cannot be turned into overs.

## What sim_params.json should carry

All new keys are optional; without them the simulator behaves as today.

1. `shock.L_match`, `shock.L_inn`: replace with the held-out sizes (lower Cholesky factors, rows = scoring, wicket):
   `L_match = [[0.0948, 0], [0.0951, 0.0787]]`, `L_inn = [[0.1718, 0], [-0.0224, 0]]`.
2. `shock.L_side` (new, 2 x 2, default zeros): `[[0.0926, 0], [0.2009, 0.1015]]`. In `simMatchRaw`, draw two
   standard normals per side once per simulated match; the side's batting innings add `L_side * g_side` to the
   match and innings shocks (same `shockVec` call).
3. `avail_q`: unchanged (by country, k = 40). Q1 gives no support for ground or month tables, so none are proposed.
   Switching to `_pooled` for every country is defensible (1.9 SE) but did not meet the bar.
4. Forecast hook (runtime option, not a parameter): `opts.availQ`, an array of equally likely overs values that
   replaces `C.avail` for one match. A forecast feed would fill it. Nothing should fill it until the rain-to-overs
   mapping is fitted on ERA5 match-day rain.
5. Not to be carried: shock sizes by country (Q2 fail) and the shock mixture (Q3, not passed). If a later retest
   passes, the form would be `shock.mix = {"p": 0.13, "lambda": 2.3, "base": 0.86}`: per match, every shock draw is
   multiplied by sqrt(base), times lambda with probability p.

Where the numbers live: `models/intl/static/conditions/shocks.json` and `overs_available.json`.

## Files

* `models/intl/conditions/weather.py`: Open-Meteo archive and forecast fetcher, cache-first.
* `models/intl/conditions/overs.py`: Q1 walk-forward (time curves, rain index, draw decomposition helpers).
* `models/intl/conditions/shocks.py`: Q2 and Q3 (held-out sizes, by-country test, shape tests).
* `models/intl/conditions/tables.py`: writes the static tables.
* `models/intl/static/conditions/grounds.csv`: 96 Test grounds with coordinates (city-level; 8 marked "check").
* `models/intl/static/conditions/overs_available.json`, `shocks.json`, `rain_index_odi.csv`.
* `data/processed/intl/test/conditions_*.parquet`: walk-forward outputs and the held-out innings table.
* `tests/test_intl_conditions.py`: 14 tests on synthetic data.

## Not verified

* Anything using real weather: ERA5 climatology, the rain-to-overs mapping, the value of a perfect forecast.
* The held-out shock sizes include the error of ratings projected forward; a better rating model (streams 7 and 8)
  should shrink the side shock in particular. Re-size after those changes.
* The draw decomposition treats the overs available and the overs needed as independent. Rain can change a pitch,
  so they are not quite.
* Shock tests rest on 153 matches. Country and ground differences smaller than the noise cannot be ruled out.
