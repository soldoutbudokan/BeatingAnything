# Test cricket: team strength and home edge (stream 7)

December 11, 2026. Stage 2 only: every number sits on the frozen `baseline` fold fits (no refits). The code takes a
variant name, so it can be re-run on stream 8's fits.

## Summary

* After stream 6's fix for unrated bowlers, the model is level with Elo on matches with many thin-record players
  and on the middle third, and loses to Elo only on matches between **established XIs** (two-way log loss 0.641
  after rescaling, Elo 0.614). There its expected first-innings lead explains 6% of the actual lead (Elo 7%) and
  its gaps are about twice too wide (lead slope 0.45 ± 0.26). The model's team levels, set at each cut-off from
  summed player ratings, correlate 0.42 to 0.98 with Elo across folds; beside Elo they add nothing.
* What Elo knows is not in the model's residuals. Team residuals barely persist from match to match (slope 0.05
  ± 0.05 at gaps under 60 days), so team offsets built from residuals cannot recover it. The likeliest cause is
  stale ratings of established players (the 14-year half-life), which is stream 8's to test.
* Rejected: thin records (no bias, no extra noise), the home edge (held-out scale 0.32 ± 0.27 of the model's,
  but cutting it does not improve the rescaled price), results beyond run margins (a margin Elo equals the
  win/loss Elo before 2023; held out it is 0.022 worse, interval through zero).
* Candidates: CANDIDATES_SUMMARY
* None gives the model a positive stack coefficient beside Elo.

TABLES_BELOW
