# Test cricket: team strength and home edge (stream 7)

December 11, 2026. Stage 2 only: every number sits on the frozen `baseline` fold fits (no refits). The code takes a
variant name, so it can be re-run on stream 8's fits.

## Summary

* Elo beats the model's ranking because the model's **team levels**, set at each cut-off from summed player
  ratings, are wrong in a way that does not show up as a persistent team residual. The model's gaps between sides
  are too wide (expected first-innings lead slope 0.69) and, beside Elo, carry nothing. The failure sits in matches
  between established XIs: there the model's expected lead explains 2% of the actual lead and its log loss is
  0.788 against Elo's 0.614. In matches with many thin-record players the model is calibrated (slope 1.0).
* Thin records, the home edge and "results beyond margins" are not the reason (tests below).
* Team offsets estimated from residuals do not help the match price. A home scale from residuals does not either.
* The price blend (stack of model and Elo, weights from earlier folds) scores RESULT_BLEND; Elo 0.607. The model
  adds nothing to Elo: its stack coefficient stays at or below zero in every candidate.
* Putting a results-based level into the simulator (the blend target, or a margin rating's gap) is the only change
  that moves the simulator towards Elo. RESULT_INSIM.

SECTIONS_BELOW
