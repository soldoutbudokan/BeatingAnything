# Weekly capture of cricket prediction-market prices

21 December 2026. Declared in `reports/cricket-market-capture-declaration-2026-12-21.md`.

## Why

Polymarket serves coarser price history as a market ages: 5-minute buckets for about two months, then 30 minutes,
then 3 hours (`reports/cricket-odds-sources-2026-12-20.md`). A price not saved in time cannot be rebuilt. Until now
the captures were made by hand.

## What was built

* `models/intl/market/capture.py`: one command for Tests, ODIs between Test nations and IPL, from Polymarket and
  Kalshi. It reuses the collectors' own functions (`collect.py`, `odi.py`, the IPL start rule in
  `models/ipl/market/prices.py`), so a stored capture has the layout the price builders already read.
* `.github/workflows/cricket-market-capture.yml`: runs it every Monday at 06:23 UTC. Modelled on
  `cricket-schedule.yml`: public-repo guard, its own concurrency group, numpy and pandas only at the pinned
  versions, a bot identity, `git pull --rebase` before the push. No secret is used.
* `tests/test_intl_market_capture.py`: 25 tests against a fake network, and the workflow file read as text.

## The store

`data/markets/captures/`, tracked in git.

* `shards/<UTC stamp>.tar`: one per run that captured something. Members are gzipped JSON with the fetch time, the
  URL and the response. A shard is written once. The code refuses to write over an existing name.
* `manifest.csv`: one line per stored member, added at the end only. It holds the member's SHA-256, a hash of its
  content without the fetch time, its size, and whether it is final.
* The earlier tars (`data/markets/test/raw_captures.tar`, `data/markets/odi/raw_captures.tar`) are indexed where
  they are: 275 members, not copied. IPL had no tracked raw copy before this; it does now.

A capture is final once Polymarket has closed the event or Kalshi has settled it. A closed Polymarket market whose
history comes back with no price at all is not final: it is asked for again each week while it is listed, so one
empty answer cannot lose a match. A final member is never fetched again. A market still open is stored again only if its prices or status changed, as a new member in a new shard.
The earlier copy stays.

The workflow also refuses to commit if an existing shard would change or if any manifest line would be removed.

`python -m models.intl.market.capture restore` unpacks the current copies under `data/raw/markets/`, where
`prices.py`, `odi.py` and the IPL price builder look.

## Rate limits and resuming

* Each request backs off for about three minutes on 429, then counts as failed.
* After two such failures in a row a source is left for the next run. Nothing is written for a market that was
  not fetched whole, so the next run starts where this one stopped.
* The run has a time budget (35 minutes in the workflow, job limit 60). Past it no request is made.
* A connection that breaks while an answer is read, or a bad body, is asked again three times. If it stays broken
  that counts as one failed market, and two in a row leave the source for the next run. A refusal (403, 404) or a
  malformed answer costs that one market. None of these ends the run, and the other source is still tried.
* Whatever was fetched is written when the run stops, also on an interrupt or a cancelled job (SIGTERM).
* In the workflow the verify and publish steps run with `always()`, so a shard written by a failed or cancelled
  run is still verified and committed. Publishing needs verify to have passed.
* An unsettled Kalshi event is not stored until its window opens (25 hours before the start). Before that the
  collector returns the last 26 hours of trading, which no price builder reads.
* Polymarket IPL: a title with "women" or "WPL" is not an IPL match. The Women's Premier League shares three
  franchise names.
* If a source cannot be listed at all, its captures are skipped, the other source is still committed, and the job
  then fails so that someone sees it.

## The declared checks

| Check | Result |
|---|---|
| 1. The second run adds nothing it already has | Pass. Run 1 wrote one shard with 77 members. Run 2 wrote none. Every file in the store has the same SHA-256 after run 2, and the manifest is byte-for-byte the same |
| 2. Imports work without numba, pyarrow and fastparquet | Pass. Both runs, `verify`, `status`, `check`, `restore` and the unit tests ran with those three blocked. The command loads numpy, pandas and the standard library only |
| 3. Stored copies match the manifest | Pass. `verify`: 352 rows, 0 errors, 0 warnings |

Both runs read the live endpoints from this container into a scratch store, which was then copied to
`data/markets/captures/` unchanged.

The code changed after those two runs: a small edit straight after run 2, then the review fixes listed below. So
the file on disk is not the one that made runs 1 and 2. Two more live runs of the final code, against a scratch
copy of the tracked store with the three packages blocked, are the check of record for it: 2 min 40 s and
2 min 15 s, Polymarket 1,814 listed / 48 wanted / 45 held / 3 open and unchanged, Kalshi 614 / 205 / 205 held,
nothing failed, no shard, and every file's SHA-256 the same before and after both. Kalshi answered 429 on 28
listing requests; all were retried. Check 1 still passes. The tracked store is the one run 1 wrote; no fix changed
a stored byte or a result.

| | Run 1 | Run 2 |
|---|---|---|
| Time | 14 minutes | 2 minutes |
| Polymarket: events listed / wanted | 1,814 / 48 | 1,814 / 48 |
| Polymarket: held as final / stored / open and unchanged | 44 / 1 / 3 | 45 / 0 / 3 |
| Kalshi: events listed / wanted | 614 / 205 | 614 / 205 |
| Kalshi: held as final / stored | 129 / 76 | 205 / 0 |
| Failed or left for the next run | 0 | 0 |
| Shard | 2.23 MB | none |

Run 1 stored the Australia v New Zealand Test that finished last week (Polymarket, 5-minute buckets, and Kalshi)
and 75 Kalshi IPL events (74 from 2026, one from 2025). Kalshi answered 429 on 91 requests in run 1; all were
retried and none failed.

The three open Polymarket markets were fetched in both runs and matched the copies taken on 20 December, so the
content hash is stable for a window that has ended.

## Growth

Mean size of one capture, gzipped, from the store (`growth.py` in the stream's scratch directory):

| | Kalshi | Polymarket at 5-minute buckets |
|---|---|---|
| Test | 23 KB (41) | 23 KB (15) |
| ODI | 16 KB (89) | 9 KB (20) |
| IPL match | 28 KB (75) | not seen yet at 5 minutes; taken as 10 KB |

A year has about 45 Tests, 100 ODIs between Test nations and 74 IPL matches.

| Part | MB a year |
|---|---|
| One final copy of each: Kalshi 4.7, Polymarket 2.7 | 7.4 |
| Polymarket copies stored while open. It closes an event about a week after the match, so nearly every match is stored once after its window ends, and about half are also caught part-way through the window | 2.7 to 3.5 |
| Kalshi copies stored while open. The window opens 25 hours before the start. A Test stays unsettled a median 5.2 days from then, an ODI 1.4, an IPL match 1.2, so a Monday run falls inside for about 66%, 23% and 17% of them | up to 1.4 |
| Tar overhead (3%) and the manifest (0.25 KB a line) | 0.5 |

**Estimate: about 12 MB a year, within 9 to 15.** The first version of this report said about 10, within 8 to 12.
It left out the Kalshi open copies, and at that time an unsettled Kalshi event was stored from the day it was
listed (about a week before an IPL match), which would have added about 3 MB more. The window rule above removes
most of that. The repository's pack is 28 MB today. Shards are already compressed and never change, so git stores
each once.

The store is 2.3 MB now. The two earlier tars (18 MB, mostly OddsPapi) are untouched.

## What cannot be tested from here

* **The runner's network location.** GitHub's hosted runners are on Azure addresses in the United States. Whether
  Polymarket's and Kalshi's public endpoints answer them, and at what rate limit, is unknown. A refusal (403) is
  recorded as a failed listing and fails the job. The first scheduled run has to be read by a person.
* **The push.** The commit, rebase and push steps were not run. They copy `cricket-schedule.yml`.
* **The steps after a failed or cancelled run.** `always()` and `steps.verify.outcome` were not run on GitHub.
  The SIGTERM path was not sent a real cancel signal by a runner. A job killed outright (no time to write) keeps
  nothing; the next run fetches it again.
* **The workflow file on GitHub.** It parses as YAML with the expected triggers, job and eight steps. GitHub's own
  checks of the expressions run only once it is on `main`.
* **The IPL Polymarket path on live data.** No IPL market falls inside the 75-day look-back in December. The
  fake-network tests cover it. The first live check is IPL 2027.
* **A long rate-limit block.** The live runs met only short 429s. Giving up and resuming is tested on the fake
  network only.

## Limits

* The first run after a long gap fetches everything since the last one. Polymarket events are listed 75 days back
  by end date. A gap longer than that loses Polymarket matches from the listing, though by then they are at 30
  minutes anyway.
* If Polymarket left an event open for more than two months after the match, a later run would store a coarser
  copy as the current one. The finer copy stays in its shard and in the manifest, but `restore` would pick the
  later one. Not seen so far.
* Five Polymarket Test events in the earlier tar hold no price at all and are indexed as final. They are from
  before the look-back and are no longer listed, so the empty-history rule does not reach them.
* If a run is killed between writing a shard and its manifest lines, `verify` warns and the shard is committed
  without lines. Its markets are fetched again by the next run. Not seen.
* Only match-result markets are captured. Kalshi's Test innings totals (`KXTESTINNINGTOTAL`) and T20Is are not.
* The job runs on `main`, so it starts once this work is merged.

## What had been seen

Before the declaration: the collectors' source, the two tars' contents, and two probes of Polymarket's listing.
After the declaration and before the runs reported here: an earlier agent on this stream started one run, which
was cut off during Kalshi rate limiting. It wrote the index of the earlier tars and no shard. Its error log (Kalshi
429s) was read. After that, three changes were made before the two runs above: an empty list of earlier tars is
now honoured (a test fault), requests are bounded by the run's time budget, and SIGTERM writes what was fetched.
The review fixes were made after runs 1 and 2 and the reviewer's third run had been seen, and before the two runs of
the final code. They change no declared pass rule.

## Changes after review

| Finding | Change | Effect on results |
|---|---|---|
| A connection broken mid-read ended the run, and the workflow then skipped verify and publish | Such errors are retried and then cost one market; listings too. Verify and publish run with `always()` | None on the stored data. 5 new tests |
| A closed Polymarket event with an empty history was stored as final | Not final unless some token has a price | None: no member written by this store is empty. 1 new test |
| Growth left out Kalshi open copies | Unsettled Kalshi events wait for their window; estimate redone | 10 MB (8 to 12) becomes 12 MB (9 to 15). 1 new test |
| A WPL fixture could pass as IPL on Polymarket | Titles with "women" or "WPL" rejected | None: none listed today. 1 new test |
| SIGTERM claim and the edit after run 2 not stated | Stated above | None |

## Commands

```
python -m models.intl.market.capture run [--minutes=40] [--lookback=75] [--only=polymarket,kalshi] [--sports=test,odi,ipl] [--store=DIR]
python -m models.intl.market.capture verify | status | check | restore [--force]
python -m unittest tests.test_intl_market_capture
```
