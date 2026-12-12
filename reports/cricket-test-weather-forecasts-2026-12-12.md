# Test cricket: weather forecasts, archived and live (stream W2)

December 12, 2026. Code: `models/intl/weather/gfs.py`, `gfs_reduce.py`, `gfs_skill.py`, `live.py`, `live_grib.py`.
Tests: `tests/test_intl_weather_forecast.py`.

## What was built

| Piece | What it does |
|---|---|
| Archive | GFS forecasts at the ground for every Test from January 2021 (238 Tests), two runs per Test, reduced to the shared per-day table |
| Skill check | Archived GFS daily rain against GSOD station rain for 107 Tests, 2021 to August 2025 |
| Live | `live.forecast_days(venue, first_day_local, days=5)`: the current GFS run from AWS, decoded with numpy, reduced by the same code as the archive. Open-Meteo (GFS) as a fallback |
| Upcoming | `python -m models.intl.weather.gfs upcoming`: the current run for upcoming Tests in `schedule.json`, through the archive route |

## Archive

Source: NOAA GFS on AWS (`noaa-gfs-bdp-pds`), one-degree files, one HTTP range request per field using the `.idx`
byte offsets. Raw bytes are saved under `data/raw/weather/gfs/1p00/<cycle>/fFFF.grb2` with a sidecar holding the URL,
fetch time and index lines.

Runs. Day one starts at 09:00 local (the start of the playing window). `matches.parquet` has no start times, and
09:00 is no later than any real start, so the rule errs early.

* "d1": the latest run public at least 24 hours before day one starts.
* "d3": the latest run public at least 72 hours before.
* A cycle at hour C counts as public at C + 5 h. On AWS, the one-degree files out to f201 are stamped 4.3 to 4.5 h
  after the cycle (checked on 2021, 2023, 2025 and 2026 runs); f384 comes at 5.2 to 5.5 h. Every archived row needs
  hours up to about f200. `issued_utc` is this public time, not the nominal cycle time. `cycle_utc` is kept as an
  extra column.
* `lead_days` = (start of the playing window on that day − `issued_utc`) in days. For d1 it runs from 1.0 to 5.7;
  for d3 from 3.0 to 7.7.
* Six runs are incomplete on AWS (3 and 7 February 2021 at 12Z and 18Z; 29 November 2022 at 12Z and 18Z). For those,
  the run 6 hours earlier is used, which is still public in time. The list is in `data/raw/weather/gfs/1p00/missing_runs.json`.
* No runs before 1 January 2021 are on AWS. The two Tests that start on 2 and 3 January 2021 have no d3 run.

Fields, interpolated bilinearly from the four surrounding grid points:

| Field | Steps | Use |
|---|---|---|
| APCP, precipitation | 3-hourly buckets | rain in the local day, rain and wet hours in the window |
| TCDC, total cloud | 6-hour means | mean cloud in the window (bad light) |
| CAPE, surface | instantaneous, 6-hourly | thunderstorm potential: the largest value within the window ±3 h |

Precipitable water was left out. It costs more per file than the other three fields together, and CAPE already
covers thunderstorm potential.

De-accumulation. GFS accumulates rain from the last multiple of 6 h. The file at hour f+3 holds a 3-hour bucket and
the file at f+6 a 6-hour bucket, so the second 3 hours are the f+6 bucket minus the f+3 bucket. A 6-hour bucket
without its first half is dropped. Small negatives are clipped to zero, because values are packed to 1/16 mm. I
checked this by hand at the SCG grid points for the 1 January 2024 12Z run. I took the 3-hour amounts from the
buckets and, separately, from the running 0-to-f totals that the files also carry. Both give the same amounts
within packing precision: for example 1.6417 mm for 42-45 h from both, and 0.9216 against 0.8784 mm for 39-42 h.
The same rule is tested on synthetic buckets.

Reduction to days. Inside each 3-hour bucket, rain is assumed to fall evenly. The day is cut at local midnight. The
window is 09:00 to 19:00 local, with daylight saving and half-hour zones handled. An hour is wet when at least
0.2 mm falls in it. A 3-hour bucket holding 0.6 mm or more therefore makes all three of its hours wet. This is
coarser than hourly data.

Download. 20,003 one-degree files (9,860 of them with cloud and CAPE), 1.80 GB of GRIB, plus about 0.3 GB of index
tails. The quarter-degree sample added 0.64 GB. The GSOD sample was 11 MB. The fetch took about 25 minutes with
8 threads.

Resolution. I took 22 Tests (87 station-days with observations) and compared one-degree with quarter-degree files
from the same runs:

| Grid | Mean rain (mm/day) | Correlation of log rain with observed | Forecast rain days | P(wet given forecast wet) | P(wet given forecast dry) |
|---|---|---|---|---|---|
| One degree | 5.32 | 0.654 | 0.61 | 0.59 | 0.09 |
| Quarter degree | 5.14 | 0.647 | 0.58 | 0.64 | 0.05 |

Between the two grids, the correlation of log rain is 0.963 and they agree on wet or dry on 92% of days. The mean
absolute difference is 1.6 mm a day. Quarter-degree files are 10 times larger and do no better against
observations on this sample. **I chose one degree.** The live route uses the same grid.

Output:

* `data/processed/intl/test/weather_forecast_days.parquet`: 2,370 rows (238 Tests × 5 days × 2 runs, less the
  10 rows with no d3 run). No missing values in rain, wet hours or cloud.
* `models/intl/static/weather/forecast_days_gfs.csv.gz`: 46 KB, the same rows rounded. `gfs.load_tracked()` reads it.

The columns are the shared `DAY_COLS` (kind "forecast", source "gfs"), then `match_id`, `run` (d1 or d3), `day`
(1-5), `cape_max_play` (J/kg), `pop_play` (live Open-Meteo only), `cycle_utc` and `res`. **Question for the lead:**
`cape_max_play` and `pop_play` sit outside `schema.DAY_COLS`. Add them to the schema if W1 uses them.

## Forecast skill

Observed: GSOD daily rain (AWS) at the nearest ISD station within 25 km of the ground, taken from W1's
`stations.csv` (rank 1). GSOD on AWS ends in August 2025. Days flagged "I" (no rain report) are dropped. The sample
has 36 stations, 107 Tests and 878 forecast-day pairs. Both runs are used, so one day can appear at two leads.

GSOD days are not local days, and the reporting hours differ by country. For each host country, the forecast is
summed over a 24-hour window shifted from 00 UTC by whichever shift between −12 h and +12 h correlates best. The
shifts were chosen on the same data, so the correlations below are slightly optimistic.

A rain day is at least 1 mm in 24 h.

By lead (days from issue to the start of the window):

| Lead day | n | Observed rain days | Forecast rain days | P(wet given forecast wet) | P(wet given forecast dry) | Corr. of log rain |
|---|---|---|---|---|---|---|
| 1 | 97 | 0.32 | 0.50 | 0.60 | 0.04 | 0.62 |
| 2 | 153 | 0.31 | 0.51 | 0.50 | 0.11 | 0.54 |
| 3 | 190 | 0.31 | 0.54 | 0.51 | 0.07 | 0.58 |
| 4 | 193 | 0.31 | 0.51 | 0.55 | 0.05 | 0.57 |
| 5 | 95 | 0.28 | 0.47 | 0.51 | 0.08 | 0.56 |
| 6 | 96 | 0.33 | 0.46 | 0.55 | 0.15 | 0.49 |

Lead 7 has too few pairs once the windows are shifted. Lead 0 (54 pairs) comes from windows shifted earlier than
the start of day one.

By host country, leads 1-3 (small samples):

| Country | n | Observed rain days | Forecast rain days | P(wet given forecast wet) | P(wet given forecast dry) | Corr. of log rain |
|---|---|---|---|---|---|---|
| Australia | 87 | 0.29 | 0.45 | 0.62 | 0.02 | 0.76 |
| Bangladesh | 29 | 0.45 | 0.52 | 0.73 | 0.14 | 0.56 |
| England | 12 | 0.33 | 0.42 | 0.60 | 0.14 | 0.84 |
| India | 12 | 0.42 | 0.58 | 0.57 | 0.20 | 0.51 |
| New Zealand | 44 | 0.16 | 0.34 | 0.27 | 0.10 | 0.52 |
| Pakistan | 82 | 0.07 | 0.11 | 0.56 | 0.01 | 0.60 |
| South Africa | 16 | 0.63 | 0.75 | 0.75 | 0.25 | 0.67 |
| Sri Lanka | 79 | 0.48 | 0.81 | 0.53 | 0.27 | 0.33 |
| West Indies | 79 | 0.35 | 0.79 | 0.42 | 0.12 | 0.28 |

What happened, by forecast amount (leads 1-3; leads 4-7 in brackets):

| Forecast mm/day | n | Observed mean mm | Observed median mm | P(observed ≥ 1 mm) | P(observed ≥ 5 mm) |
|---|---|---|---|---|---|
| under 0.2 | 155 (132) | 0.2 (0.6) | 0 | 0.02 (0.04) | 0.01 (0.03) |
| 0.2-1 | 57 (64) | 1.2 (1.5) | 0 | 0.23 (0.19) | 0.11 (0.13) |
| 1-3 | 83 (76) | 3.1 (4.5) | 0 | 0.35 (0.41) | 0.16 (0.26) |
| 3-10 | 100 (80) | 11.0 (6.3) | 1.9 | 0.61 (0.56) | 0.42 (0.31) |
| 10 and over | 45 (32) | 13.4 (29.0) | 6.1 (13.5) | 0.67 (0.78) | 0.53 (0.59) |

Quantiles, leads 1-3: forecast against observed rain on the same days.

| Quantile | 50% | 75% | 90% | 95% | 99% | SD |
|---|---|---|---|---|---|---|
| Forecast mm | 1.1 | 4.4 | 10.1 | 13.6 | 24.3 | 5.3 |
| Observed mm | 0.0 | 2.0 | 11.9 | 25.4 | 60.4 | 19.5 |

How to read forecast rain (for W1's mapping into a model fitted on observed rain):

1. A dry forecast is reliable. Under 0.2 mm, only 2-4% of days had 1 mm or more. Sri Lanka and the West Indies
   are the exceptions: there, 12-27% of days forecast under 1 mm turned out wet.
2. GFS forecasts too many wet days, but each one too lightly. It forecasts 1 mm or more on about half of all days;
   about 30% had it. Below 3 mm, a forecast is more likely dry than wet (P 0.2-0.4). The observed SD is 3.7 times
   the forecast SD, and the observed 95th and 99th percentiles are about twice the forecast ones.
3. Do not use forecast millimetres as if they were observed millimetres. Map them to a probability of a rain day
   and a distribution of observed amounts. The forecast-amount table above is that mapping in its simplest form:
   forecasts under 0.2, 0.2-1, 1-3, 3-10 and over 10 mm correspond to about 0.03, 0.2, 0.4, 0.6 and 0.7 chance of a 1 mm day.
   Observed amounts given a wet forecast are heavy-tailed. Alternatively, quantile-map forecast onto observed rain
   at the same grounds.
4. Skill falls slowly with lead. P(wet given forecast dry) rises from 0.04 at lead 1 to 0.15 at lead 6. The
   correlation falls from 0.62 to 0.49. Day 5 of a Test seen from the d1 run is at lead 5-6, so it carries real
   but weak information.
5. Skill is lowest in the tropical, convective places: Sri Lanka and the West Indies (correlation about 0.3). It is
   highest in Australia and England.

Limits: GSOD rain has known gaps and its reporting periods vary. The sample is small by country (12-87 pairs). It
says nothing about rain inside the playing window, because GSOD is daily. W1's ISD hourly data (to August 2025)
could check `rain_play_mm` and `wet_hours_play`.

## Live forecasts

`models.intl.weather.live.forecast_days(venue, first_day_local, days=5)` returns rows in the shared schema
(`DAY_COLS` first, then `cape_max_play` and `pop_play`). It returns `schema.empty_days()` for an unknown ground, a
bad date, dates beyond 15 days or any failure. It never raises. Days the run does not reach are left out. It uses
only the standard library, numpy and pandas.

The primary source is `gfs-aws`, the current GFS run read from AWS and decoded in numpy. The GFS one-degree fields
use GRIB2 template 5.3 (complex packing with second-order spatial differencing). I wrote a numpy decoder for
templates 5.0, 5.2 and 5.3 on regular lat-lon grids (`live_grib.unpack`). On 616 archived messages (APCP, TCDC
and CAPE, from both GFS v15 and v16 files) its values match eccodes to 1.4e-14. It also matches eccodes on
synthetic 5.0 and 5.3 messages built in the tests. The live route uses the archive's own fetch, de-accumulation and
reduction functions, so live and archive rows are the same kind of number.

* For 17 December, the live function and the decoder route (`gfs upcoming`) give identical rows at the Wanderers
  and at Adelaide.
* It takes about 4 s per fixture (around 130 small requests, 8 threads). The time limit is 8 s per request with 2
  tries, and 60 s per call.
* In-process cache: fixtures in one build share decoded files.
* The run is the latest whose index exists at the needed hours. `issued_utc` = cycle + 5 h, or the fetch time if
  that is earlier.

The fallback source is Open-Meteo: `api.open-meteo.com/v1/forecast`, `models=gfs_seamless`, hourly
`precipitation`, `precipitation_probability`, `cloud_cover` and `cape`, in UTC (`timeformat=unixtime`). It is used
only if AWS fails. Hourly precipitation is taken as the sum over the preceding hour, and cloud as an instant spread
over the hour around it. `issued_utc` is the fetch time, because the API does not name the run. Its rows say
`source = "open-meteo-gfs"`. They are hourly and on a finer grid, so they are not identical to the archive.

What could not be tested here:

1. Open-Meteo answers 429 from this machine. The parser is tested only on responses built in the documented shape:
   plain and model-suffixed keys, nulls, missing fields, and error bodies.
2. Whether GitHub's runners reach the AWS bucket quickly.

On the first real run in GitHub Actions, check:

* For the Wanderers on 17 December, `forecast_days(...)` returns 5 rows with `source == "gfs"` and a recent
  `issued_utc`. Check the time taken per fixture (expect under 10 s).
* Force the fallback with `forecast_days("the wanderers stadium", "2026-12-17", sources=("open-meteo",))`. It
  should return 5 rows with `source == "open-meteo-gfs"` and non-NaN `pop_play` and `cape_max_play`. If `pop_play`
  or `cape_max_play` is NaN, `gfs_seamless` does not offer that field: harmless. If every row is empty, print the
  raw response. The likely causes are key names or `time` as ISO strings.
* For the same fixture, the two sources should broadly agree on daily rain and cloud.
* A fixture 20 days out returns an empty frame at once, and an unknown venue does the same.

## Forecasts for the 17 December Tests

GFS 12 December 06Z run, public by 11:00 UTC, one degree. Fetched with the decoder from this machine. The numpy
live route gives the same rows.

South Africa v England, the Wanderers, Johannesburg:

| Day | Date | Lead days | Rain 24 h mm | Rain 09-19 mm | Wet hours 09-19 | Cloud 09-19 | CAPE max J/kg |
|---|---|---|---|---|---|---|---|
| 1 | 17 Dec | 4.8 | 0.64 | 0.27 | 0 | 0.46 | 393 |
| 2 | 18 Dec | 5.8 | 3.04 | 1.18 | 2 | 0.65 | 968 |
| 3 | 19 Dec | 6.8 | 0.48 | 0.01 | 0 | 0.67 | 334 |
| 4 | 20 Dec | 7.8 | 0.96 | 0.67 | 2 | 0.63 | 483 |
| 5 | 21 Dec | 8.8 | 6.74 | 3.51 | 5 | 0.99 | 1068 |

Australia v New Zealand, Adelaide Oval (the fixture starts at 11:00 local; the window here is still 09-19):

| Day | Date | Lead days | Rain 24 h mm | Rain 09-19 mm | Wet hours 09-19 | Cloud 09-19 | CAPE max J/kg |
|---|---|---|---|---|---|---|---|
| 1 | 17 Dec | 4.5 | 0.36 | 0.20 | 0 | 0.47 | 3 |
| 2 | 18 Dec | 5.5 | 0.00 | 0.00 | 0 | 0.16 | 0 |
| 3 | 19 Dec | 6.5 | 0.00 | 0.00 | 0 | 0.32 | 0 |
| 4 | 20 Dec | 7.5 | 0.00 | 0.00 | 0 | 0.47 | 0 |
| 5 | 21 Dec | 8.5 | 0.00 | 0.00 | 0 | 0.79 | 0 |

How to read these, using the skill tables. Adelaide is forecast dry, and dry forecasts are reliable. The
Wanderers forecast has thunderstorm conditions on days 2 and 5. A 3 mm forecast means roughly a 0.6 chance of a
rain day. These leads are 5-9 days, beyond most of the skill sample, so they should be refreshed nearer the start.
The file is `data/processed/intl/test/weather_forecast_upcoming.csv`. It also covers the 26 December Tests to the
end of the run (16 days), so their days 3-5 are empty.

## What failed or is unfinished

* Rain-day skill is measured on daily totals only. Skill for rain inside the playing window is untested.
* The Open-Meteo fallback is untested end to end (see above).
* Day-night Tests and real start times: the archive uses 09:00 local as the start, as the schema does.
* The run-substitution list is built from what failed to download. A future rerun that hits a transient failure
  would step that run back too. It would still not look ahead.
* `gfs upcoming` waits for a run's f384 file, so it can be up to 6 h behind the live function.

## Commands

    # archive tools (this machine): pip install eccodes in a separate venv
    python -m models.intl.weather.gfs plan        # Tests, runs, files, size estimate
    python -m models.intl.weather.gfs fetch       # resumable; steps back from incomplete runs
    python -m models.intl.weather.gfs build       # parquet + tracked csv.gz
    python -m models.intl.weather.gfs upcoming    # current run for schedule.json fixtures
    python -m models.intl.weather.gfs_skill       # skill and resolution tables (fetches the GSOD sample)
    python -m models.intl.weather.live_grib check 300   # numpy decoder against eccodes on archived files
    # no decoder needed
    python -m models.intl.weather.live "the wanderers stadium" 2026-12-17
    python -m unittest tests.test_intl_weather_forecast
