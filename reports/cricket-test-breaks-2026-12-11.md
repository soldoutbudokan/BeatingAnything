# Test cricket: sharp breaks, tested (stream 3)

Written 11 December 2026. Scripts: `models/intl/breaks/`. Results: `models/intl/static/breaks_test.json`.

## Summary

* 19 hypotheses were declared before any outcome was computed (`models/intl/breaks/hypotheses.py`). Four more
  reported changes could not be tested or dated.
* Four hold after a Holm correction: **England's batting under Stokes and McCullum**, **Pakistan's spin pitches
  from October 2024**, **India's turning pitches from February 2021**, and **a smaller home edge since 2023**.
  The live model misses all four in its own residuals. For Pakistan, England and the home edge it also misses
  them on held-out matches.
* Three pass only before the correction: the Kookaburra seam in Australia, South Africa under Conrad, and soft
  Dukes balls in England in 2025. None is robust.
* Every rule change fails: the DRS changes of 2016 and 2021, the saliva ban, home umpires, bat limits, and the
  World Test Championship. None leaves a mark the data can see.
* Season-to-season moves left in the model's residuals are heavy-tailed. Most seasons move very little; a few
  jump. That supports a Huber penalty on the season walk.
* Terms recommended, in order of expected value: a home edge that moves by year; an England batting regime step;
  a Huber penalty on the host-season walk; a Pakistan spin-pitch step. A team-by-season walk comes last.

## Method

* **Data.** One row per ball, from `frame.parquet`, summed to one row per match and batting side. Model residuals
  come from the live model. In-sample: `resid_full_early` (2016 to March 2024) plus `resid_full` (July 2024 to
  October 2026). Held-out: each match comes from the latest walk-forward fold whose cut-off precedes it.
* **Measures.** All are on the log scale, so an effect of 0.10 means about 10% more. They are: runs per dismissal
  (`log_rpw`), runs per ball (`log_rr`), bowler wickets per pace ball or per spin ball, LBW against bowled, and
  boundaries against 1-3 run strokes. The home edge is log runs per dismissal of the home side minus that of the
  away side. Draw share is the only measure not on the log scale.
* **Test.** A difference in differences: target after minus target before, minus the same for the control group
  over the same dates. Global changes have no control group; for those it is a plain before-and-after change,
  with a placebo measure where one exists. Standard errors come from a bootstrap over matches (1000 draws), so they
  are clustered by match.
* **Pass rule (declared).** The primary measure moves in the expected direction with one-sided p < 0.05. "Holds"
  means it still passes after a Holm correction across the 19. "Weak" means it passes only uncorrected.
* **Does the model miss it?** The same test is run on the live model's residuals. A residual effect is part of the
  break that the model's smooth walk and its player ratings did not absorb. The held-out residual level shows the
  same for forecasts.
* **Robustness (not declared).** Each test is rerun with windows cut to two years either side. A placebo version
  moves the break two years earlier.

## Hypotheses and results

Effect: DiD on the primary measure, ± bootstrap SE. Resid: the same DiD on the live model's in-sample residuals.
HO: the held-out residual level in the after window, target minus control. n: Tests in the target before / after.

| id | Change (date, scope) | Source | Declared test | Effect | Resid | HO | Verdict |
|---|---|---|---|---|---|---|---|
| H01 | Kookaburra seam lining and double lacquer, first Tests in Australia in the 2021-22 Ashes (1 Dec 2021; host Australia) | [ESPNcricinfo](https://www.espncricinfo.com/ci/content/story/1510752.html), [Wisden](https://www.wisden.com/series/australia-vs-india-m-202425/cricket-news/explained-how-the-2021-kookaburra-update-helped-nuke-batting-averages-worldwide) | Pace wickets per ball up; Australia vs other hosts; 2016-21 vs 2021-26 (n 26/27) | +0.197 ± 0.089 (rpw −0.20 ± 0.09) | +0.11 ± 0.06 | +0.08 ± 0.06 | Weak. Two-year window: +0.12 ± 0.18; placebo +0.14. Looks like a drift, not a jump |
| H02 | Same ball, all Kookaburra hosts vs Dukes/SG hosts | as H01 | Pace wickets per ball; same windows (n 113/108) | +0.014 ± 0.065 | +0.09 ± 0.05 | 0.00 ± 0.05 | Fails |
| H03 | Saliva ban (9 Jun 2020; permanent from 1 Oct 2022; global) | [ICC](https://www.icc-cricket.com/news/interim-regulation-changes-approved), [ICC 2022](https://www.icc-cricket.com/news/icc-announces-changes-to-playing-conditions) | Pace minus spin wicket rate down; 2017-20 vs Jul 2020-23 | −0.057 ± 0.068 | −0.05 ± 0.05 | | Fails |
| H04 | Home umpires in Tests, Jul 2020 to Apr 2022 (global) | [ICC](https://www.icc-cricket.com/news/interim-regulation-changes-approved), [ESPNcricinfo](https://www.espncricinfo.com/ci/content/story/1310322.html) | LBW rate of home bowlers vs away bowlers (bowled as placebo) up while umpires were local (n 339/72) | +0.06 ± 0.18 | | | Fails |
| H05 | Covid era: bubbles, empty grounds (Jul 2020 to Apr 2022) | as H04 | Home edge; Oct 2016-Mar 2020 vs Covid era | −0.09 ± 0.09 | 0.00 ± 0.05 | | Fails |
| H06 | DRS umpire's-call zone widened to the outside of the stumps (1 Oct 2016; global) | [ESPNcricinfo](https://www.espncricinfo.com/ci-icc/content/story/1031741.html) | LBW vs bowled per ball up; 3 years either side | +0.05 ± 0.08 | | | Fails |
| H07 | DRS wicket zone raised to the top of the bails (announced 1 Apr 2021; global) | [ESPNcricinfo](https://www.espncricinfo.com/print/story/1257516) | LBW vs bowled up; 3 years either side | −0.08 ± 0.09 | | | Fails |
| H08 | Bat edge 40mm, depth 67mm (from 28 Sep 2017; global) | [ICC](https://www.icc-cricket.com/news/new-playing-conditions-set-to-be-introduced) | Boundaries vs 1-3 run strokes down; 3 years either side | −0.03 ± 0.04 (rpw −0.11 ± 0.04) | | | Fails on the primary. Runs per dismissal did fall, but with no control group that is the general trend |
| H09 | World Test Championship (1 Aug 2019; global) | [ECB](https://ashes.ecb.co.uk/news/1296623/inaugural-icc-world-test-championship-to-begin-at-edgbaston) | Draw share down; 4 years either side | +0.034 ± 0.038 (run rate 0.00 ± 0.01) | | | Fails: draws did not fall |
| H10 | Home edge shrinks, 2023 on vs 2017-20 (global) | `CRICKET-TEST-PLAN.md` fault 2 (already seen, so confirmatory) | Home edge down (n 152/153) | **−0.205 ± 0.071** | **−0.11 ± 0.05** | −0.06 ± 0.03 | **Holds; model misses.** Not one jump: see below |
| H11 | India turning pitches, from the Chennai and Ahmedabad Tests (1 Feb 2021; host India) | [ESPNcricinfo](https://www.espncricinfo.com/print/story/1254786), [ESPNcricinfo](https://www.espncricinfo.com/print/story/1250862) | Spin wickets per ball up; India vs other hosts (n 23/26) | **+0.316 ± 0.112** (rpw −0.25 ± 0.09) | **+0.23 ± 0.09** | +0.02 ± 0.09 | **Holds.** In sample the model misses it; by 2023 the walk had caught up. Two-year window +0.47 ± 0.23; placebo +0.02. A jump |
| H12 | Pakistan flat pitches, Rawalpindi rated below average twice (Mar 2022 to Jan 2023) | [ESPNcricinfo](https://www.espncricinfo.com/page2/content/story/1304793.html), [ESPN](https://www.espn.com/cricket/story/_/id/35242929/pak-vs-eng-2022-23-test-series-rawalpindi-pitch-earns-second-average-rating-2022) | Runs per dismissal up (n 5/8) | +0.21 ± 0.19 | +0.12 ± 0.10 | | Fails (too few Tests) |
| H13 | Pakistan spin pitches; Multan pitch re-used (15 Oct 2024; host Pakistan) | [ESPNcricinfo](https://www.espncricinfo.com/ci/content/story/1455093.html), [ESPNcricinfo](https://www.espncricinfo.com/ci/content/story/1455250.html) | Spin wickets per ball up; Pakistan vs other hosts (n 11/8) | **+0.721 ± 0.171** (rpw −0.53 ± 0.14) | **+0.44 ± 0.12** | **+0.46 ± 0.11** | **Holds; model misses, held-out too.** Spin wickets come about 58% faster than the model expects. Pace wicket rate unchanged (+0.25 ± 0.22) |
| H14 | England flatter home pitches under Stokes (from 2 Jun 2022; host England) | [Daily Star](https://www.thedailystar.net/node/3295106), [ESPNcricinfo](https://www.espncricinfo.com/ci/content/story/1510752.html) | Visiting sides' runs per dismissal in England vs visitors elsewhere (n 24/31) | +0.005 ± 0.111 | +0.02 ± 0.07 | −0.04 ± 0.06 | Fails. The rise in English batting averages is England's own batting (H15), not the pitches |
| H15 | England batting under McCullum and Stokes (first Test 2 Jun 2022; team) | [ICC](https://www.icc-cricket.com/news/brendon-mccullum-appointed-england-mens-test-head-coach) | Runs per ball up; England batting vs all other teams (n 50/49) | **+0.244 ± 0.037** (rpw +0.19 ± 0.09) | **+0.10 ± 0.02** | **+0.075 ± 0.025** | **Holds; model misses, held-out too.** Two-year window +0.31; placebo −0.01. A clean jump. Opponents batting against England: no change |
| H16 | South Africa under Shukri Conrad (first Test 28 Feb 2023; team) | [ICC](https://www.icc-cricket.com/news/south-africa-announce-appointment-of-new-mens-team-head-coaches) | Runs per dismissal up (n 19/26) | +0.297 ± 0.143 | +0.13 ± 0.09 | +0.13 ± 0.07 | Weak. Two-year window +0.30 ± 0.17 |
| H17 | India under Gambhir (first Test 19 Sep 2024; team) | [BCCI](https://www.bcci.tv/news/article/mr-gautam-gambhir-appointed-as-head-coach-team-india-senior-men) | Runs per dismissal down (n 25/23) | +0.024 ± 0.139 | −0.11 ± 0.08 | −0.07 ± 0.08 | Fails |
| H18 | Pakistan's UAE "home" Tests coded neutral (until 11 Dec 2019) | [ESPNcricinfo](https://www.espncricinfo.com/page2/content/story/1209620.html) | Pakistan minus opponent residual runs per dismissal in the UAE, 2016-19 (n 10) | | −0.02 ± 0.10 | | Fails: the neutral coding costs nothing |
| H19 | Soft Dukes balls in England, 2025 season (host England, ball) | [ESPNcricinfo](https://www.espncricinfo.com/ci/content/story/1494310.html), [Tribune](https://www.tribuneindia.com/news/sports/india-england-tests-soft-dukes-ball-to-be-examined-after-complaints) | Pace wickets per ball down, 2025 vs Jun 2022-Sep 2024 (n 20/6) | −0.435 ± 0.167 | −0.25 ± 0.10 | −0.31 ± 0.11 | Weak (Holm p = 0.07). The model misses it, but it did not last: in 2026 English pace wickets were back above the control (+0.13 ± 0.09, held-out) |

Holm-adjusted p-values: H13 0.0002, H15 < 0.0001, H10 0.033, H11 0.038, H19 0.07, H01 0.19, H16 0.24; the
rest are 1.0.

Notes on what holds:

* **England (H15).** England's run rate against the rest of the field went from about level (2018-21) to +30%
  in 2022, +46% in 2023 and +17-24% since. The model has player ratings with a 14-year half-life. It absorbs
  about 60% of this in sample and still misses 7.5% on held-out balls. The jump is in style, not results:
  England score faster, but their runs per dismissal rose much less (+0.19 ± 0.09).
* **Home edge (H10).** By calendar year the raw edge was 0.08-0.19 in 2012-16 (except 0.43 in 2013), 0.26-0.34
  in 2017-20, 0.04 in 2021, 0.26 in 2022 and 0.00-0.14 since. It moves in eras and does not fit one break date.
  The model's single `ha` term leaves a residual home edge of +0.05 to +0.11 in most years of 2018-22 (2021: −0.03) and −0.10 to
  −0.13 in 2024-25.
* **Pakistan (H13).** Spin wickets per ball were 0.72 log points (about double) above the control after the
  Multan re-use. Runs per dismissal fell by 41%. The held-out residual is as large as the in-sample one, so the
  stiff season walk had not moved by the next cut-off.
* **India (H11).** The in-sample residual (+0.23) shows the walk lagged the 2021 change. The held-out residual
  after 2023 is zero, so it caught up after two or three seasons.

## Exploratory change points (not declared)

For each sequence, the search finds the single split with the largest |z| for the after-minus-before change. The
p-value comes from permuting the order of the seasons or series (2000 draws). Each family is then
Bonferroni-corrected. Families: host x season on raw measures (33 sequences, from 2003); host x season on model
residuals (10, from 2016); team batting and bowling by series on model residuals (20, from 2016). A permutation
null with no time order also rejects a smooth drift, so a hit on raw data is not proof of a jump. The residual
families test for jumps the walk missed.

| Family | Sequence | Split | Effect | z | p (perm) | p (Bonferroni) |
|---|---|---|---|---|---|---|
| host x season, raw | Australia, pace wickets per ball | after 2022/23 | +0.36 | 4.8 | 0.0005 | **0.016** |
| host x season, raw | West Indies, spin wickets per ball | after 2005 | +0.75 | 4.6 | 0.004 | 0.13 |
| host x season, raw | Australia, runs per dismissal | after 2017/18 | −0.23 | −4.1 | 0.011 | 0.36 |
| host x season, raw | India, pace wickets per ball | after 2017/18 | +0.35 | 4.0 | 0.012 | 0.38 |
| host x season, raw | South Africa, pace wickets per ball | after 2016 | +0.21 | 4.3 | 0.014 | 0.46 |
| host x season, residual | Bangladesh, runs per dismissal | after 2025 | +0.21 | 4.7 | 0.024 | 0.24 |
| team x series, residual | South Africa batting | after the Feb 2024 New Zealand tour | +0.22 | 3.3 | 0.058 | 1.0 |

Only one survives the correction: Australian pace wickets, up 0.36 from the 2023/24 season. It points the same
way as H01 but starts two seasons after the reported ball change. Much of it is the 2025/26 Ashes season (+0.35
against other hosts that year alone). No team or host residual series has a jump that survives the correction.
The search has little power for single teams.

## Is drift smooth? The heavy-tail test

Steps are host-country season-to-season changes in log runs per dismissal and log dismissals per ball (seasons
with two or more Tests). The null keeps each season's own sampling noise (its matches, resampled) and adds a
Gaussian walk step whose variance is fitted by moments. 4000 simulations.

| Series | Steps | Walk SD (tau) | Excess kurtosis (null) | Share beyond 2.5 SD (null) | p (kurtosis / tail) |
|---|---|---|---|---|---|
| Raw runs per dismissal, 2003 on | 221 | 0.17 | 0.51 (−0.06) | 3.2% (1.1%) | 0.049 / 0.019 |
| Raw dismissals per ball | 221 | 0.16 | 0.48 (−0.07) | 2.7% (1.1%) | 0.051 / 0.046 |
| Residual runs per dismissal, 2016 on | 103 | 0.043 | 0.09 (−0.20) | 4.9% (0.9%) | 0.21 / 0.005 |
| Residual dismissals per ball | 103 | 0.048 | 2.99 (−0.19) | 5.8% (0.9%) | 0.0005 / 0.001 |
| Residual runs per dismissal, without West Indies | 90 | 0.017 | 0.75 (−0.23) | 10% (0.8%) | 0.05 / 0.0005 |
| Residual dismissals per ball, without West Indies | 90 | 0.0 | 0.08 (−0.27) | 3.3% (0.8%) | 0.19 / 0.054 |

* Yes, moves are heavy-tailed. Raw season steps have more large moves than a Gaussian walk plus sampling noise
  would give. In the model's residuals the effect is sharper: the typical leftover step is small (SD 0.02-0.05),
  but 5-10% of steps lie beyond 2.5 SD, against about 1% expected.
* The largest residual steps are West Indies 2021 to 2021/22 (wickets −0.32, the flat March 2022 series against
  England), Bangladesh 2025 to 2025/26 (runs per dismissal +0.20), India 2019/20 to 2020/21 (−0.37), and England
  2024 to 2025 (wickets −0.24, the soft-Dukes summer).
* West Indies' season labels are often a single series, so its walk is in effect a series walk. Even without
  the West Indies, the residual tail is four to twelve times what a Gaussian walk gives.
* For scale: the walk penalty of 3000, read as a Gaussian prior, implies a step SD of about 1/√3000 = 0.018 per
  season on each class logit. That fits the small moves. It cannot fit the 0.2-0.7 moves seen at India 2021,
  Pakistan 2024 or England 2025.

## Specification of terms for the refit (stream 8)

Do not change rule-level or ball-level terms: every rule test failed, and both ball effects are weak or did not
last. The recommendations below are in order of expected value on held-out match outcomes.

### 1. Home edge that moves by year (H10; also stream 7)

* Design: replace the fixed `ha` block (`home_edge`, `home_edge_spin`) with one column pair per calendar year
  (`home_edge|2019`, `home_edge_spin|2019`, ...). Use the same signed value (+1 when the home side bats, −1 when
  it bowls), and add the block to `RW_BLOCKS` so years are tied by a random-walk penalty (`rw_ha`). Keep the
  first year on the `l0` ridge.
* Why a walk and not a step: the edge rose in 2017-20 and fell after; no single date fits. A walk with a
  moderate penalty, chosen on outcome loss in the other folds, follows eras.
* Forecasting: a new year inherits the last fitted year. The held-out residual (−0.06) says the current fixed
  edge overstates home sides, which goes straight into win probabilities. Every match is affected, so expected
  value is highest here.
* Risks: the per-year edge is identified only by home-minus-away within the same host-season, so it does not
  fight `cs`. It does overlap with any team-by-season term (the home team is usually the host). Fit it before
  adding those. With about 40 Tests a year the walk penalty must be stiff enough that one series does not swing
  the edge. Coordinate with stream 7, which owns the home edge.

### 2. England batting regime step (H15)

* Design: a new block `regime` with K−1 class coefficients per declared (team, side, start date). The first entry
  is England batting from 2022-06-02. Set it to 1 on balls England face on or after that date. Give it its own
  ridge key (`regime`, light, for example 2-5, the scale of `cov`). Use all classes, because the change is in
  shape (more boundaries and fewer dots), not only in the mean.
* End date: one report says McCullum was removed as Test coach and Stokes retired in mid-2026. I could not pin
  the date down, so it is **unverified**. Held-out England batting after July 2026 is still +0.05 ± 0.03 over the
  model (3 Tests). Leave the step open-ended for now. Add an end step only once the date is sourced and a few
  Tests have been played.
* Why a named step: the effect is large (+27% run rate, cleanly at the date, placebo null), it is still missed
  on held-out balls (+7.5%), and England play more Tests than anyone.
* Risk: the step soaks up the batting ratings of players who only played under the new regime (Brook, Duckett
  as an opener, Smith, Bethell). Their player terms shrink toward the role prior and the step takes the shared
  part. Forecasts for England are unaffected, but exported player ratings for those batters would be biased down.
  Check by comparing those players' `bat` coefficients with and without the step. Players who span both eras
  (Root, Stokes, Crawley, Pope) identify the step.

### 3. Huber penalty on the host-season walk (`cs`, `cs_spin`)

* Design: in `RWFitter.fg`, replace the quadratic difference penalty with a Huber one. For difference d, with
  scale λ = `rw` (keep 3000) and knee δ: loss λ·d²/2 when |d| ≤ δ, and λ·(δ|d| − δ²/2) beyond. Gradient
  λ·clip(d, −δ, δ). In `hessian_diag`, use λ where |d| ≤ δ, and a small floor (for example λ·δ/|d|) beyond. Pick
  δ from 0.02, 0.05 and 0.1 on outcome loss in the other folds. The `gs` walk can stay quadratic; no global
  rule change showed a jump.
* Why: residual steps are heavy-tailed (above). India 2021 and Pakistan 2024 show the stiff walk lagging real
  jumps by one to three seasons. Huber keeps the small moves smooth and lets a few seasons jump. It needs no
  named dates, so no hindsight.
* Risks: (a) one-off seasons, such as the 2025 soft Dukes or the flat West Indies series in March 2022, now jump
  fully. The forecast for the next season inherits the jump through `last`, and then reverts in reality (England
  2026 did). Consider forecasting a new season as a partial pull back toward the host mean, and test both.
  (b) Breaks inside a season label (Pakistan 2024/25 changed between the first and second England Tests) cannot
  be represented. Item 4 covers that case. (c) West Indies' labels are often single series, so its walk is
  looser in effect.

### 4. Host policy step: Pakistan spin pitches from 2024-10-15 (H13)

* Design: block `policy`, one pair of columns per declared (host, date): a step on all balls in that host from
  the date, plus a step on spin balls (as `cs_spin` does). Light ridge (`policy`, for example 5). The first entry
  is Pakistan from 2024-10-15. India from 2021-02-01 (H11) is optional: it holds in sample, but by 2023 the walk
  had absorbed it, so it adds little to forecasts now.
* Why a step: the effect is the largest found (spin wickets about double, held-out miss +0.46). It starts in the
  middle of a season label, which `cs` cannot represent.
* Risks: Pakistan hosts about four Tests a year, so the expected gain is limited to those matches. The policy may
  depend on the opponent: the assistant coach said pace pitches against Bangladesh and spin against England. The
  step averages over that. If Huber (item 3) is adopted, check whether the step still adds anything.

### 5. Team-by-season walk on batting and bowling (H16 and exploratory hits; lowest value)

* Design: `bat_team_season` and `bowl_team_season` blocks, team x season labels on a Huber walk, stiff, sitting
  beside the static `bat_team` and `bowl_team` priors.
* Evidence is weak: South Africa under Conrad passes only before correction (+0.30 ± 0.14; held-out +0.13 ±
  0.07). India under Gambhir fails. No team series has a residual jump that survives correction.
* Risks: this is the term most likely to soak up player ratings. A squad turnover looks just like a team
  shift. The term also overlaps with the yearly home edge for home sides. Add it only after items 1-4, with a
  penalty chosen on outcome loss in the other folds, and check that player ratings for heavily capped players
  hardly move.

### Not recommended

* A shorter half-life as a remedy for breaks. The breaks are local (one host, one team), so a shorter half-life
  would throw away player information everywhere to catch them. Stream 8 should still re-choose the half-life on
  outcome loss, but with items 1-4 in place.
* Steps for ball changes. The Kookaburra effect in Australia is weak and drifts; across all Kookaburra hosts it
  is null. The 2025 Dukes effect lasted one season.
* Steps for rule changes (DRS 2016 and 2021, saliva, bat limits, WTC, home umpires). All null.
* A home flag for Pakistan in the UAE. Null (H18).

## Not tested or unverified

* Day-night pink-ball Tests (first: Adelaide, 27 Nov 2015,
  [ESPNcricinfo](https://www.espncricinfo.com/story/what-we--the-first-day-night-test-2015-1143576)): the frame
  has no day-night flag. Building one from a sourced fixture list is a small follow-up.
* SG ball changes in India: SG denied any change in 2021
  ([ESPNcricinfo](https://www.espncricinfo.com/print/story/1250862)). No dated change was found.
* Dukes batch changes in 2019 and 2022: no dated source. Only the 2025 complaints are sourced (H19).
* Which other boards took the reinforced Kookaburra, and when: **unverified**. H02 used the Australian date.
* A lasting BCCI pitch policy from 2021: **unverified**. H11 tests a host-level shift dated by the
  Chennai and Ahmedabad Tests.
* The start date of the 2021 DRS bails change: announced 1 April 2021. I did not find the date it took effect.
  The test uses 21 April 2021.
* The return of neutral umpires: the ICC ratified it in April 2022. I did not confirm the first Test with neutral
  officials. The test uses 1 May 2022.
* The end of McCullum and Stokes as England's Test pairing (about mid-2026): **unverified**.
* WTC over-rate penalties: sourced, but they affect points, not balls, so they were not tested.

## Files

* `models/intl/breaks/hypotheses.py`: the declared list (written before the tests were run), plus what was not
  tested.
* `models/intl/breaks/common.py`: aggregation, residual loading, the match-clustered bootstrap DiD.
* `models/intl/breaks/test_breaks.py`: runs the declared tests and applies the Holm correction.
* `models/intl/breaks/robustness.py`: two-year windows and placebo dates.
* `models/intl/breaks/explore.py`: the change-point search.
* `models/intl/breaks/heavytail.py`: the heavy-tail test.
* `models/intl/breaks/write_json.py`: writes `models/intl/static/breaks_test.json`.

Run order: `test_breaks`, `robustness`, `explore`, `heavytail`, `write_json` (each as
`python -m models.intl.breaks.<name>`). Total under two minutes on one core. Intermediate files go to the
scratchpad `breaks/` folder.
