# Test cricket: weather in the model

> **Correction, 22 December 2026.** The Test forecasts scored below were simulated with the overs each bowler really bowled, which no
> forecast knows, so the simulator's scores are a little too good: on the 258 decided Tests of 2019 to 2026 its two-way log loss was
> 0.5985 that way and is 0.6073 with bowling plans from earlier Tests. The text below is as first written. See
> [cricket-fresh-eyes-2026-12-22.md](cricket-fresh-eyes-2026-12-22.md).

December 12, 2026. Two parts: the lead's review and the model that is published (this section), then stream W1's
report on the observed data and its first model (from "Declared tests" on). The forecast archive and the live
forecast are in `reports/cricket-test-weather-forecasts-2026-12-12.md`.

## What is published, and what the tests say

The published Test build now takes the time available from the weather at the ground. Within 8 days of a
day's play it uses the NOAA GFS forecast; further out it uses the ground's rain record for that half-month.
`INTL_TEST_WEATHER=0` gives the build without weather.

* **Measured rain sorts draws from results.** On 480 Tests (2015 to 2026) the time-only draw chance has AUC
  0.64 with the rain measured during the match, 0.52 with the host-country curve.
* **The forecast carries part of that, weakly.** Up to six days ahead, a day forecast dry had a wet hour 3% of
  the time; a day forecast wet (over 5 mm in playing hours) 42% of the time.
* **No test shows a better price.** On 153 held-out Tests the build with the forecast is within noise of the
  build without weather: two-way +0.005 [-0.001, +0.012], three-way +0.002 [-0.011, +0.015].
* **Two-way is slightly worse in every weather run** (+0.005 to +0.006, intervals touching zero). The cause is not
  found: the favourite's mean two-way chance is the same with and without weather (71.0%).
* **10 of the 17 draws in the backtest went 350 overs or more.** They lost little time, so no weather input finds them.

## Why a second model

W1's model takes a fixed 8 overs off for every wet playing hour. With the match's own measured rain it scored
+0.022 (SE 0.047) on overs log-likelihood against the host-country curve, and W1 concluded that rain does not help.
The raw data says otherwise:

| Wet playing hours, measured | Tests | Drawn | Time-only draw chance, country curve | With measured rain |
|---|---|---|---|---|
| 0 | 189 | 12% | 21% | 17% |
| 0-2 | 78 | 8% | 20% | 16% |
| 2-5 | 61 | 8% | 21% | 18% |
| 5-10 | 58 | 17% | 20% | 30% |
| 10-15 | 27 | 26% | 20% | 43% |
| over 15 | 15 | 47% | 21% | 61% |

(Tests from 2015 with weather on four or more days. The time-only chance runs high for every model; the
simulator sets the level.) A point prediction is punished whenever the station and the ground disagree, rain falls
in a break, or time is made up. The second model (`models/intl/weather/cond.py`) fixes no rate:

* **Curves.** The overs available given W5 (wet playing hours over the five days) are a Kaplan-Meier curve of the
  832 Tests since 2001 with weather, weighted by a Gaussian kernel in log(1 + W5). A dry match has a median of
  431 overs; 10 wet hours, 370; 15 wet hours, 342.
* **Bandwidth.** Chosen on Tests before 2015 only, by leave-one-year-out log loss of the time-only draw chance
  (0.2 and 0.3 tie; wider is worse). Where Tests are sparse the kernel widens until it rests on 25 Tests.
* **Forecast days.** Each day's wet hours are drawn from what was measured on past Test days with a similar forecast:
  1,785 forecast-observation pairs (2021 to 2025-08), by lead time (under 3.5, 3.5 to 6, 6 to 8 days) and
  forecast rain in playing hours (five bins). Past 8 days the forecast is not used.
* **Other days.** Drawn from the ground's half-month rain record as a two-state Markov chain (W1's climatology).

## Tests of the second model

Declared before the runs: the same walk-forward as W1 (each year scored with curves from Tests before it, the rain
record from weather before it), scored on the overs log-likelihood and on the log loss of the time-only draw chance
against the published host-country curve. The forecast table uses pairs from before the year for 2023 on; for 2021
and 2022 it uses the other years (there are no earlier pairs).

| Comparison | Tests | Draws | Overs log-likelihood | Draw log loss |
|---|---|---|---|---|
| Measured rain (look-ahead) against country curve | 480 | 66 | +0.096 [+0.041, +0.158] | -0.015 [-0.036, +0.006] |
| Rain record against country curve | 480 | 66 | +0.074 [+0.027, +0.129] | +0.002 [-0.007, +0.010] |
| Forecast (24 h before) against rain record | 238 | 31 | +0.002 [-0.032, +0.037] | -0.003 [-0.018, +0.014] |
| Forecast against country curve | 238 | 31 | +0.049 [+0.006, +0.096] | -0.001 [-0.013, +0.012] |

Higher overs log-likelihood is better; lower draw log loss is better. The overs likelihood improves clearly. The
draw log loss does not: measured rain is -0.029 [-0.058, -0.002] against the rain record on 2015 to 2020 and
-0.003 [-0.025, +0.019] on 2021 to 2026.

Simulator, adopted build, eight folds, 153 held-out Tests (136 decided, 11.1% drawn). Differences are
against the build without weather, 95% paired bootstrap.

| Time available from | Two-way | Three-way | Draw log loss | Draws quoted | Draw AUC | Two-way diff | Three-way diff | Draw diff |
|---|---|---|---|---|---|---|---|---|
| Host-country curve (no weather) | 0.626 | 0.883 | 0.326 | 12.0% | 0.71 |  |  |  |
| Rain record (`wxc_clim`) | 0.632 | 0.880 | 0.318 | 11.7% | 0.72 | +0.006 [+0.000, +0.012] | -0.003 [-0.020, +0.013] | -0.008 [-0.025, +0.007] |
| Forecast 24 h before (`wxc_fc`, published method) | 0.631 | 0.885 | 0.323 | 11.2% | 0.72 | +0.005 [-0.001, +0.012] | +0.002 [-0.011, +0.015] | -0.002 [-0.014, +0.010] |
| Measured rain, look-ahead (`wxc_obs`) | 0.632 | 0.878 | 0.315 | 11.7% | 0.72 | +0.006 [-0.001, +0.014] | -0.005 [-0.029, +0.018] | -0.011 [-0.034, +0.011] |

Draw price by how wet the forecast was:

| Forecast wet hours (mean of draws) | Tests | Drawn | No weather | Forecast |
|---|---|---|---|---|
| 0-1 | 48 | 8.3% | 11.5% | 8.8% |
| 1-2.5 | 25 | 8.0% | 11.0% | 8.9% |
| 2.5-4.5 | 41 | 14.6% | 13.3% | 12.2% |
| over 4.5 | 39 | 12.8% | 12.1% | 14.7% |

Against the market (36 Tests with a three-way closing consensus, 2025-26): three-way 1.064 without weather, 1.087
with the forecast; the market 1.041. At 24 hours: 0.929, 0.958 and 0.966. On the 41 Tests with any closing draw
price, 17.1% were drawn; the market (median of sources) quoted 15.4%, the build without weather 9.5%, the rain
record 9.8% and the forecast 8.5%. So weather does not close the draw gap to the market on these Tests. The sample
is too small to call.

## Tried and dropped

* **Extra kernel weight on same-country Tests** (3x): draw log loss -0.014 against -0.015 without. No gain.
* **A power per host country on the pooled curves** (`fit_theta`): -0.012. No gain; the option stays in the code, off.
* **W1's fixed-rate model**: kept in `timelost.py` with hooks `clim_fixed` and `observed_fixed` so its numbers below
  can be rebuilt.

## Fixture prices with weather (built 12 December, 16:06 UTC)

| Date | Match | Without weather (published this morning; A / B / draw) | With weather | Weather used |
|---|---|---|---|---|
| 17 Dec | South Africa v England, Wanderers | 49.0 / 44.4 / 6.6 | 47.9 / 45.5 / 6.5 | Forecast for four days, rain record for the fifth; 3.2 wet hours expected |
| 17 Dec | Australia v New Zealand, Adelaide | 53.8 / 35.9 / 10.2 | 55.2 / 37.6 / 7.1 | Forecast for four days; 1.5 wet hours |
| 26 Dec | Australia v New Zealand, MCG | 55.7 / 36.6 / 7.7 | 54.5 / 38.4 / 6.9 | Rain record; 1.8 wet hours |
| 26 Dec | South Africa v England, Centurion | 47.5 / 46.2 / 6.1 | 48.1 / 45.2 / 6.5 | Rain record; 3.2 wet hours |

Outside England the rain record says less time is lost than the host-country curve does, so draws fall by up to
four points (Mirpur in February: 11.6% to 7.5%). For English summer Tests they rise by up to two points.

## Not done

* Rain's effect on runs and wickets (beyond time lost) is not tested.
* Hourly observations end on 24 August 2025 in the public buckets, so the forecast table and the measured-rain
  tests stop there.
* The fallback forecast source (Open-Meteo) cannot be reached from the build machine and is untested end to end.
* The schedule job has not yet run on GitHub with the forecast; the first run should be checked.

## Rebuild

```
python -m models.intl.weather.cond tune                # bandwidth, Tests before 2015
python -m models.intl.weather.walkforward cond         # walk-forward of the curves
for k in clim:clim fc:forecast obs:observed; do UNC_VARIANT=adopted python -m models.intl.backtest sim adopted \
  --name wxc_${k%%:*} --edit models.intl.uncertainty.sizing:edit_lofo --job-edit models.intl.weather.hooks:${k##*:}; done
python -m models.intl.weather.cond static              # live tables
python -m models.intl.weather.snapshot                 # static/weather/results_test.json
python -m models.intl.method test                      # method page
python -m models.intl.schedule test                    # fixture prices with weather
```

---

# Stream W1: observed weather and the first (fixed-rate) model

The rest of this file is W1's report. Its bottom line, that rain does not help, applies to its fixed-rate model.

## Declared tests (written before any of them was run)

The model (`models/intl/weather/timelost.py`). A Test's overs available A = min(450, A0 - alpha x W5). W5 is the
wet playing hours (hours of 09:00-19:00 local with rain) summed over the five scheduled days. A0 is the overs the
match would have had in the dry. It has a Kaplan-Meier curve, censored as in the conditions stream: a draw at T
overs shows A0 = T + alpha x W5; a result shows A0 >= T + alpha x W5. alpha is chosen by leave-one-year-out
log-likelihood on the training years only, from a fixed grid (0 to 26 overs per wet hour). The A0 curve is pooled
over countries in the primary models; the variants marked "c" shrink it by country (k = 40).

**Framework.** The conditions stream's walk-forward: each calendar year 2015-2026 is scored with models fitted on
Tests from 2010 to the end of the year before. The climatology and the rain-to-wet-hours table for a year use
weather days before 1 January of that year only. Scores per match: the log-likelihood of the overs available (draw:
probability of A in the 10-over bin it ended in; result: probability that A is at least the overs it lasted) and
the log loss of the time-only draw chance (overs a result needs from the by-country curve, draws censored). The
baseline is M0, the published by-country curve (k = 40 toward pooled).

**T1 (look-ahead ceiling).** Observed wet hours on the match days (W5 of the match itself) against M0. Pass: mean
gain in overs log-likelihood over M0 above twice its standard error, better in more than half the 12 years, and
draw log loss not worse (its change below zero or within one standard error). Observed weather is not known before
a match, so every T1 number is look-ahead.

**T2 (usable before a match).** W5 drawn from the ground's climatology for the match dates (a two-state Markov
chain per day, from the half-month table), the same alpha and A0 as T1. Same pass rule as T1.

**Reported, not tested:** T1c and T2c (A0 by country), the pooled curve M1, all of these on the 2023-2026 Tests
alone, and by host country.

**D1 Simulator.** Variant `adopted` with the held-out shock sizes (`--edit models.intl.uncertainty.sizing:edit_lofo`,
`UNC_VARIANT=adopted`), all eight folds, 3,000 simulations per match, the harness's seeds. Two runs:
`adopted:wx_clim` (`--job-edit models.intl.weather.hooks:clim`: opts.availQ from the climatology for the ground
and dates, model and climatology fitted on data before the fold's cut-off) and `adopted:wx_obs`
(`hooks:observed`, the match's own observed weather: an upper bound, look-ahead). Each against `adopted:lofo`:
two-way and three-way log loss with 95% paired bootstrap intervals over matches; draw calibration (overall, by
quarter of quoted draw chance, by host country); simulated against real match length. Adoption bar for
`wx_clim`: three-way log loss better than `adopted:lofo` with the 95% interval of the difference below zero, or the
point estimate better on both two-way and three-way with neither interval wholly above zero and draw calibration
not worse. Nothing is tuned on these matches: alpha, the A0 curve and the climatology come from the walk-forward
fits before each cut-off with settings fixed above.

**D2 Market.** `python -m models.intl.market.score` on `adopted:wx_clim` beside `adopted:lofo`, scorer rules
unchanged: does the draw gap to the market (model 9.4%, market 15.7% on 36 closing-priced Tests) narrow? Reported,
not used for any choice.

**Added after the first T1/T2 run, before running it (T1m, T2m).** The first run showed that the observed-weather
model loses most where the station saw a wet match that lasted (Headingley 2015: 19 wet hours measured, a result
in 363 overs) or a dry one that was drawn: a point prediction with no room for the station being wrong. It also
quoted English draws far too often, and English stations are half-hourly airport reports that log light drizzle
as wet hours where Indian 3-hourly synops do not. Two changes, both chosen on training data only: alpha by host
country (each country with at least 20 training Tests gets its own alpha, chosen by leave-one-year-out on its
training Tests), and for observed days a mixture that trusts them with weight pi (grid 0.5, 0.7, 0.85, 1;
chosen by log-likelihood on the training Tests, with the A0 curve fitted on the same Tests) and draws them from
the climatology otherwise. A control, T2p, gives every match one pooled climatology (the mean of every
ground's rows over the whole year) with the T2 model: if T2p does as well as T2, the gain is the shape of the curve,
not the weather at the ground and time. T1m and T2m are scored with the same rules and pass bar as T1 and T2. Because they were
designed after seeing T1 and T2, a pass is weaker evidence than a pass of T1 or T2 would have been.

## Data

**Stations** (`models/intl/static/weather/stations.csv`, `stations.py`). For each of the 96 grounds, up to three ISD
stations (hourly reports) within 75 km and two GHCN-Daily stations (daily totals) within 40 km, ranked by distance
+ height gap / 50 m + 40 x (1 - coverage). The ground's height is taken from the nearest station. Coverage for ISD is
measured from the bucket listings (bytes per station-year, 2001-2025), because `isd-inventory.csv` is complete only
from 2020. 196 ISD and 90 GHCN stations in all. The best ISD station is a median 8 km from the ground; only one ground
(Brian Lara Academy, 36 km to Piarco) is more than 30 km away. Seven grounds have a best station with under half the
years covered (Kanpur, Dharamsala, Hamilton, Mohali, the Wanderers, Khulna, Arnos Vale).

**Downloads** (`observed.py fetch`). 4,150 ISD station-years (11.7 GB raw, stored gzipped as 1.1 GB) and 90 GHCN
station files, all under `data/raw/weather/` with a fetch log. **The public ISD copy (global-hourly and GSOD buckets)
ends on 24 August 2025.** After that only GHCN daily totals exist, and GHCN rain is thin or missing for many of these
stations (South Africa, Sri Lanka, Zimbabwe, the Caribbean).

**Reduction.** Hourly reports to one row per ground and local day in the shared schema: rain amounts (cumulative
synop totals differenced, spread over their hours), wet playing hours (present-weather codes or one-hour amounts
of 0.2 mm or more; 3-hourly synops are scaled from the hours they report), cloud. GHCN's observer day is matched to
the local day by a shift chosen per country where ISD and GHCN overlap (Australia, India, South Africa and seven
others: -1 day; England, New Zealand, Bangladesh, Ireland: 0).

**Coverage of Test days** (906 Tests since December 2001, five scheduled days each, 4,530 days):

| Host | Days | Rain 24 h | Rain in play | Wet hours in play | Cloud | Any wetness measure |
|---|---|---|---|---|---|---|
| Australia | 605 | 99.8% | 94.2% | 94.2% | 88.9% | 100% |
| Bangladesh | 345 | 79.4% | 69.0% | 80.3% | 83.8% | 89.0% |
| England | 770 | 98.2% | 91.0% | 96.1% | 82.2% | 98.7% |
| India | 495 | 22.0% | 20.4% | 93.3% | 94.1% | 93.5% |
| Ireland | 15 | 100% | 53.3% | 66.7% | 66.7% | 100% |
| New Zealand | 425 | 63.1% | 21.9% | 81.9% | 48.0% | 81.9% |
| Pakistan | 190 | 69.5% | 58.9% | 78.4% | 77.4% | 81.6% |
| South Africa | 500 | 51.0% | 42.2% | 92.4% | 83.6% | 94.2% |
| Sri Lanka | 445 | 73.5% | 60.9% | 77.3% | 94.8% | 84.5% |
| UAE | 155 | 53.5% | 47.1% | 100% | 96.8% | 100% |
| West Indies | 430 | 63.7% | 68.6% | 94.0% | 88.1% | 94.2% |
| Zimbabwe | 155 | 7.1% | 12.3% | 84.5% | 76.1% | 84.5% |
| **All** | 4,530 | 68.6% | 59.4% | 89.4% | 83.3% | 92.5% |

Before 25 August 2025, 95.7% of Test days have a wetness measure; from then on, 32.0% (GHCN totals only). 90.1% of
all Tests have all five days. Of the 153 backtest Tests (2023 on), 109 have all five days and 33 have none.

**Climatology** (`models/intl/static/weather/climatology.csv`, 300 kB, `climatology.py`). From every day of every
year (2001 to November 2026), not only match days: per ground and half-month point (days within 15 days either
side, so smoothed over the calendar), the rain-day chance (>= 1 mm), mean daily rain, mean wet playing hours, the
chance of a wet day (>= 0.5 wet hours) after a dry and after a wet day, and ten quantiles of wet hours on wet days.
Grounds with few days are shrunk toward their country (60 days; 30 wet days for the quantiles). Days with a daily
total but no hourly reports get the mean wet hours of days with similar totals in that country
(`static/weather/wet_from_rain.csv`). Mid-December examples, mean wet playing hours a day and chance of a wet day:
the Wanderers 0.68 h, 24%; MCG 0.32 h, 9%; Old Trafford 2.4 h, 58%; Perth 0.07 h, 3%; Chinnaswamy 0.37 h, 7%.

## The time-lost model: walk-forward results (T1, T2)

480 Tests, 2015 to 2026, each year scored with models fitted on 2010 to the year before (66 drawn). Gain in mean
overs log-likelihood per match over M0 (positive is better), with its standard error and years better out of 12;
change in time-only draw log loss (negative is better).

| Model | Overs log-lik vs M0 | Years better | Draw log loss vs M0 | Time-only draw quoted / actual |
|---|---|---|---|---|
| M1 pooled curve | +0.020 (0.010) | 10 | -0.004 (0.002) | 20.4% / 13.8% |
| **T1 observed rain (look-ahead)** | +0.022 (0.047) | 7 | +0.001 (0.014) | 22.6% |
| **T2 climatology** | +0.115 (0.034) | 11 | +0.010 (0.006) | 22.2% |
| T1c (A0 by country, look-ahead) | +0.038 (0.044) | 8 | -0.002 (0.013) | 22.4% |
| T2c (A0 by country) | +0.110 (0.032) | 11 | +0.009 (0.005) | 22.0% |
| T1m (alpha by country, pi; look-ahead; post hoc) | +0.032 (0.042) | 7 | +0.006 (0.012) | 22.5% |
| T2m (alpha by country; post hoc) | +0.092 (0.032) | 11 | +0.013 (0.006) | 22.3% |
| T2p control: one pooled climatology for every match | +0.097 (0.033) | 10 | +0.008 (0.003) | 22.9% |

M0 quotes a time-only draw chance of 20.7%. Every time-only draw chance here is too high (actual 13.8%): the
"overs a result needs" curve, shared by all models, is the cause (the conditions stream found the same).

* alpha (overs lost per wet playing hour, chosen on training years) was 8 in nine of the 12 years (4 to 12 in the
  others). On the full data it is 8.
* **T1 fails.** +0.022 with a standard error of 0.047. The observed weather does carry signal: among drawn Tests the
  correlation between measured wet hours and overs lost (450 - overs bowled) is 0.60. But a point prediction is
  punished hard when the station and the ground disagree. The worst cases: Queens Sports Club 2017 (10 wet hours,
  drawn at 432 overs), Headingley 2015 (19 wet hours, a result in 363 overs), Basin Reserve 2018 (dry, drawn at
  362). Letting the observed days be wrong some of the time (T1m) did not help: pi was chosen as 1 (full trust) in
  every year, because it was chosen in sample against an A0 curve fitted on the same Tests. That choice is biased
  toward trust; a held-out choice of pi was not run.
* **T2 fails the declared bar** on the draw criterion. The overs likelihood passes (+0.115, 3.4 standard errors,
  11 of 12 years), but the time-only draw log loss is worse by 0.010 (1.6 standard errors).
* **Most of T2's gain is the shape of the curve, not the weather at the ground.** The control T2p, which gives every
  Test the same pooled climatology, gains +0.097. T2 minus T2p is +0.019 (SE 0.011), better in 7 of 12 years, and
  +0.002 (SE 0.006) on draw log loss. On 2023-2026 Tests alone: T2 +0.097 (SE 0.046), T2 minus T2p +0.016 (0.014).
  The mixture of shifted dry curves fits the spread of overs available better than a Kaplan-Meier curve by country;
  the ground and season add a little that does not clear two standard errors.
* By host country, T2 against M0 (overs log-lik): West Indies +0.32, Pakistan +0.32, Zimbabwe +0.39, Australia
  +0.19, Bangladesh +0.17, Sri Lanka +0.09, South Africa +0.04, India +0.02, England +0.01, New Zealand -0.01.
  **England is the weak point**: T2 gives English Tests a median of 401 overs (control 422) and a time-only draw
  chance of 26.6% against 10.0% drawn. English stations are half-hourly airport reports that log light drizzle;
  Indian ones are 3-hourly synops. Country-specific alpha (T2m) was meant to absorb this and made the total worse.

## Forecasts (T3, for W2)

The model takes per-day rows in the shared schema whatever the source (`timelost.quantiles(days, country, venue)`).
A day of kind "forecast" is handled as follows (`timelost.forecast_w`, `FC_WEIGHT`, `FC_DRY_MM`):

* Model rain is spread thin, so the forecast's own wet hours are not used when it gives rain amounts. A daily total
  under 1 mm is dry. Otherwise the day gets the mean measured wet hours of days with that much rain in the host
  country (`wet_from_rain.csv`), which already maps a daily amount to the observed scale.
* Each draw of the match uses the forecast's value with weight lambda(lead) and a climatology draw otherwise:
  0.85 for the day itself, 0.8 at one day, 0.7 at two, 0.6 at three, 0.5 at four, 0.4 at five, then 0.3, 0.2.
  **These weights are not fitted**; there is no archive of past forecasts here. With W2's archive they should be
  chosen walk-forward on the same overs likelihood (T3), and the dry threshold checked by matching the forecast's
  rain-day frequency to the observed one at each ground (quantile mapping).
* Days the forecast does not cover come from climatology, with the Markov chain carried on from the last day.

## The simulator (D1)

Variant `adopted`, held-out shock sizes (`edit_lofo`), 153 held-out Tests (136 decided), 3,000 pre-toss
simulations per match. The weather model for each fold (alpha, the A0 curve, the climatology and the rain table) was
fitted on data before the fold's cut-off; alpha was 8 in every fold. Differences against `adopted:lofo` with 95%
paired bootstrap intervals over matches (negative is better).

| Run | Two-way | Three-way | Draw log loss | Draws said / was | Overs sim / real | Runs sim / real |
|---|---|---|---|---|---|---|
| `adopted:lofo` (published) | 0.6260 | 0.8830 | 0.3258 | 12.0% / 11.1% | 285.8 / 283.8 | 1,017 / 1,017 |
| `adopted:wx_clim` | 0.6286 | 0.8808 | 0.3215 | 11.9% | 286.5 | 1,019 |
| difference | +0.0026 [-0.0026, +0.0081] | -0.0021 [-0.0189, +0.0141] | -0.0043 [-0.0204, +0.0112] | | | |
| `adopted:wx_obs` (look-ahead upper bound) | 0.6324 | 0.8803 | 0.3176 | 12.0% | 286.9 | 1,020 |
| difference | +0.0064 [+0.0011, +0.0120] | -0.0027 [-0.0274, +0.0198] | -0.0083 [-0.0324, +0.0142] | | | |

The observed-weather run used observed days for 109 of these Tests, part of them for 11 and climatology for the 33
with none (mostly since September 2025), so it is an upper bound only for the first group.

Draws by quarter of the published run's quoted draw chance (%):

| Quarter | Said: lofo | wx_clim | wx_obs (look-ahead) | Drawn |
|---|---|---|---|---|
| Q1 | 4.9 | 4.5 | 5.0 | 2.6 |
| Q2 | 8.7 | 8.6 | 7.8 | 7.9 |
| Q3 | 12.4 | 13.4 | 13.4 | 7.9 |
| Q4 | 22.4 | 21.4 | 22.0 | 26.3 |

By host country, draw chance said (lofo / wx_clim / wx_obs) against drawn, and simulated overs (lofo / wx_clim)
against real:

| Host | Tests | Draw said | Drawn | Overs sim | Overs real |
|---|---|---|---|---|---|
| Australia | 18 | 10.9 / 9.0 / 8.9 | 11.1 | 286 / 289 | 257 |
| Bangladesh | 15 | 12.4 / 10.4 / 11.0 | 6.7 | 284 / 288 | 300 |
| England | 26 | 9.4 / 12.7 / 11.9 | 7.7 | 274 / 270 | 287 |
| India | 18 | 7.0 / 6.3 / 7.6 | 5.6 | 278 / 279 | 275 |
| Ireland | 2 | 12.5 / 25.2 / 21.9 | 0 | 300 / 283 | 232 |
| New Zealand | 16 | 16.6 / 14.9 / 16.1 | 18.8 | 302 / 304 | 323 |
| Pakistan | 12 | 20.4 / 16.1 / 17.3 | 16.7 | 319 / 324 | 283 |
| South Africa | 13 | 4.9 / 4.4 / 3.7 | 0 | 250 / 251 | 271 |
| Sri Lanka | 12 | 15.3 / 15.2 / 14.9 | 16.7 | 298 / 300 | 311 |
| West Indies | 13 | 15.4 / 17.1 / 16.2 | 23.1 | 282 / 280 | 274 |
| Zimbabwe | 8 | 13.6 / 14.6 / 14.6 | 12.5 | 306 / 306 | 257 |

**D1 verdict: fail.** The climatology run is not shown better or worse than the published one on any measure; its
three-way point estimate is slightly better and its two-way slightly worse, so it does not meet either form of the
declared bar. Even the match's own observed weather moves the three-way log loss by only -0.003 with an interval of
+-0.025, and makes the two-way loss slightly but clearly worse (+0.006 [+0.001, +0.012]). The weather mostly moves
draw chances between countries (England up, Australia and Pakistan down), and the total draw rate stays where it
was.

## Market (D2)

`python -m models.intl.market.score adopted:lofo adopted:wx_clim adopted:wx_obs`, rules unchanged.

| Closing consensus, 36 Tests (34 decided) | lofo | wx_clim | wx_obs (look-ahead) | Market |
|---|---|---|---|---|
| Draw quoted | 9.4% | 9.5% | 9.0% | 15.7% (drawn 19.4%) |
| Two-way minus market | +0.036 [-0.053, +0.131] | +0.039 [-0.051, +0.136] | +0.039 [-0.052, +0.137] | |
| Three-way minus market | +0.023 [-0.083, +0.147] | +0.016 [-0.071, +0.110] | +0.065 [-0.049, +0.205] | |

24 hours out (34 Tests): draws 9.7% (lofo), 10.1% (wx_clim), 9.4% (wx_obs) against the market's 15.0% (drawn 17.6%).
**The draw gap to the market does not narrow.** Even the match's own observed rain leaves it. The missing draws on
these Tests are not about the time available; they are in how the simulated match uses its time, as the conditions
stream found.

## Live use (E): the schedule build

For every Test, `schedule.py` now calls `models/intl/weather/fixture.for_fixture`. It builds five day rows: forecast
rows from W2's `models.intl.weather.live.forecast_days` when the first day is within 16 days (inside a try/except;
any failure or an empty table falls back), climatology for the rest. It turns them into 40 equally likely overs
values (`opts.availQ`) with the live model (`static/weather/timelost.json`: alpha 8, the A0 curve fitted on 689
Tests since 2010; `climatology.csv` and `wet_from_rain.csv` from every year). Each fixture records under `weather`:
the source, the median overs available, the mean wet hours, the chance of a dry match, alpha, and per day the kind,
the forecast rain, lead and issue time, and the climatological rain-day chance and wet hours. If anything fails, the
fixture keeps the host country's curve and the record says why. Everything it reads is tracked and small; it needs
only numpy, pandas and the standard library. `INTL_TEST_WEATHER=0` turns it off. The ODI build is untouched (the
new code runs only for `test`).

Fixture prices from one run on 12 December, with weather and with `INTL_TEST_WEATHER=0` (same feed, lineups and
seeds; written to a scratch directory, not to `docs/`). Win A / win B / draw, %.

| Date | Match | Weather used | Median overs | With weather | Without |
|---|---|---|---|---|---|
| 2026-12-09 | Australia v New Zealand, Perth | forecast + climatology | 438.5 | 58.1 / 35.2 / 6.6 | 57.6 / 33.0 / 9.3 |
| 2026-12-17 | Australia v New Zealand, Adelaide | forecast + climatology | 430.5 | 55.2 / 36.8 / 7.8 | 53.8 / 35.9 / 10.2 |
| **2026-12-17** | **South Africa v England, Wanderers** | forecast + climatology | 420.5 | **47.6 / 45.3 / 7.0** | 49.0 / 44.4 / 6.6 |
| 2026-12-26 | Australia v New Zealand, MCG | forecast + climatology | 431.0 | 56.3 / 37.1 / 6.5 | 55.7 / 36.6 / 7.7 |
| 2026-12-26 | South Africa v England, Centurion | forecast + climatology | 416.0 | 48.6 / 45.1 / 6.2 | 47.5 / 46.2 / 6.1 |
| 2027-01-03 | South Africa v England, Newlands | climatology | 434.0 | 43.5 / 50.3 / 6.0 | 43.6 / 49.0 / 7.3 |
| 2027-01-04 | Australia v New Zealand, SCG | climatology | 433.0 | 54.0 / 36.6 / 9.3 | 53.6 / 34.6 / 11.6 |
| 2027-06-18 | England v Australia, Trent Bridge | climatology | 405.5 | 51.2 / 38.1 / 10.7 | 52.1 / 39.1 / 8.7 |
| 2027-07-08 | England v Australia, Edgbaston | climatology | 397.5 | 52.1 / 35.9 / 11.9 | 53.0 / 37.9 / 9.0 |

The South African country curve has a median of 426 overs. For the Wanderers the GFS run of 12 December 11:00 UTC
gave 0.6, 3.0, 0.5, 1.0 and 6.7 mm for the five days (leads 5 to 9 days); with climatology for the share of draws
not trusting the forecast, the model expects 3.1 wet hours over the match and a median of 420.5 overs. The draw
moves from 6.6% to 7.0%, against the bookmakers' 15.8%. The weather lowers the draw chance in most fixtures outside
England (by up to 4.6 points, Sylhet) and raises it in English summer Tests, where the
backtest says it already quotes too many draws (by 0.1 to 2.9 points).

**Should it stay on?** D1 found no difference from the published build in either direction. The wiring is in as
asked; whether the published prices should use it is for the lead. With `INTL_TEST_WEATHER=0` in the workflow the
build is exactly as before.

## What failed

* T1 (observed rain, look-ahead) and T2 (climatology) both failed their declared bars; T1m and T2m (post hoc) too.
* Most of T2's gain in overs likelihood comes from the model's shape, not the weather at the ground (control T2p).
* D1: the simulator with weather is not better on two-way, three-way or draw log loss; the look-ahead run is not
  better either, and slightly worse on two-way.
* D2: the draw gap to the market stays (9.5% against 15.7% at the close).
* English wet hours from half-hourly airport reports overstate time lost; English draws go up when they should not.

## Not done

* F (does rain change runs and wickets beyond time lost) was not run.
* pi (trust in observed days) was chosen in sample; a held-out choice was not run.
* T3 (W2's archived forecasts through this model) was not run here; the forecast weights are defaults.
* No ground altitude data: the station height gap is measured from the nearest station, not the ground.
* Observed weather after 24 August 2025 is thin (GHCN only). A source for recent hourly reports would fill it:
  NOAA's own access service (www.ncei.noaa.gov, blocked here) serves ISD and GSOD to the present.

## Rebuild

```
# raw station lists first: isd-history.csv (noaa-isd-pds), ghcnd-stations.txt and ghcnd-inventory.txt (noaa-ghcn-pds)
python -m models.intl.weather.stations list        # bucket listings per year (sizes give ISD coverage)
python -m models.intl.weather.stations             # stations.csv
python -m models.intl.weather.observed fetch       # about 12 GB raw, 1.1 GB gzipped
python -m models.intl.weather.observed reduce      # station days (about 10 min on three cores)
python -m models.intl.weather.observed grounds     # ground days, Test days and coverage
python -m models.intl.weather.walkforward          # T1, T2 and the variants (2 min)
python -m models.intl.weather.walkforward static   # static/weather/{climatology.csv, wet_from_rain.csv, timelost.json}
UNC_VARIANT=adopted python -m models.intl.backtest sim adopted --name wx_clim \
    --edit models.intl.uncertainty.sizing:edit_lofo --job-edit models.intl.weather.hooks:clim
UNC_VARIANT=adopted python -m models.intl.backtest sim adopted --name wx_obs \
    --edit models.intl.uncertainty.sizing:edit_lofo --job-edit models.intl.weather.hooks:observed
python -m models.intl.weather.simreport adopted:lofo adopted:wx_clim adopted:wx_obs
python -m models.intl.market.score adopted:lofo adopted:wx_clim adopted:wx_obs
python -m models.intl.schedule test --out /tmp/sched      # INTL_TEST_WEATHER=0 for the country curve
```

## Files

* `models/intl/weather/stations.py`, `observed.py`, `climatology.py`, `timelost.py`, `walkforward.py`,
  `hooks.py`, `simreport.py`, `fixture.py`
* `models/intl/static/weather/stations.csv`, `climatology.csv`, `wet_from_rain.csv`, `timelost.json`
* `models/intl/schedule.py` (Test branch only), `tests/test_intl_weather.py` (12 tests on synthetic data)
* Gitignored: `data/raw/weather/{isd,ghcn}/`, `data/processed/intl/weather/` (station, ground and Test days,
  walk-forward output, hook logs), `data/processed/intl/backtest/adopted/*/sim_wx_{clim,obs}.parquet`
