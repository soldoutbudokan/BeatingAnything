# Declaration: weekly capture of cricket prediction-market prices

Written 21 December 2026, before the capture command was run.

## What is tested

This stream builds a tool, not a forecast. No model is scored and no parameter is fitted. Three checks are
declared.

1. **The second run adds nothing it already has.** `python -m models.intl.market.capture run` is run twice in a
   row against the live Polymarket and Kalshi endpoints, into a scratch copy of the store.
   Pass: the second run writes no member for any market the first run stored as final, every shard from the first
   run is byte-for-byte unchanged (same SHA-256), and the manifest after the second run starts with the manifest
   after the first run, byte for byte. Markets still open may be stored again, but only if their content changed.
2. **Imports.** Every module the capture command loads imports with numba, pyarrow and fastparquet blocked.
   Pass: the command's `status` and `verify` sub-commands and the unit tests run under the blocking path.
3. **Stored copies match the source.** `verify` re-reads every stored member and compares its SHA-256 with the
   manifest. Pass: no mismatch, no missing shard.

## Data

Live listings and price histories from `gamma-api.polymarket.com`, `data-api.polymarket.com` and
`api.elections.kalshi.com`, read without a key on 21 December 2026 from this container. The existing tracked
captures (`data/markets/test/raw_captures.tar`, `data/markets/odi/raw_captures.tar`) are indexed, not changed.

## What had been seen before this was written

* The collectors' source (`models/intl/market/collect.py`, `odi.py`, `models/ipl/market/collect.py`).
* The member counts and sizes in the two tracked tars.
* Two probes of Polymarket's event listing: `end_date_min` works on `/events/keyset`; listing open cricket events
  plus those closed with an end date in the last 60 days took 28 requests and 23 seconds (84 open, 1,257 closed;
  15 Tests and 28 ODIs among them).
* No capture run had been made.

## What cannot be tested from here

Whether GitHub's hosted runners (Azure addresses in the United States) are served by the three hosts at all, and
at what rate limit. The first scheduled run has to be read by a person.
