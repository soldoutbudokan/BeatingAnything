# Test cricket: simulator uncertainty (stream 6)

December 11, 2026.

## Declared tests (written before any of them was run)

**T1 Bit-identity.** With `shock.L_side`, `opts.teamAdj`, `opts.homeScale`, `opts.availQ` and `opts.diag` absent,
the new sim.js gives the same raw output as the old for the same seed. Pass: identical digests of the summary and
the raw histograms on at least three real Tests from a baseline fold, three ODIs on the published ODI parameters,
and three synthetic Tests and ODIs.

**T2 Held-out shock sizes.** The baseline folds re-simulated with L_match, L_inn and L_side sized on other folds'
held-out residuals. Two versions: leave one fold out (lofo) and strict (earlier folds only; the first fold keeps its
in-sample sizes and no side shock). Pass: two-way log loss below the baseline's 0.706 by more than the paired
bootstrap noise (the 95% interval of the difference excludes zero), and the best log-odds scale nearer 1.

**T3 Match length and draws (task C).** Simulated against actual on the 153 held-out Tests, toss known, innings by
innings. Hypotheses, each with what would confirm it:

* H1 The per-ball model's run and wicket rates are biased out of sample. Check: held-out runs and wickets,
  expected against actual given the real balls. Confirmed if the bias explains most of the run and over gap.
* H2 The shocks are too small, and with them the spread of innings lengths. Bigger wicket shocks lengthen the
  average innings (balls per wicket is convex in the wicket log-odds). Confirmed if the held-out sizes close a
  large part of the gap in overs and draws.
* H3 Simulated innings 1 and 2 end too early (fewer overs per innings than actual at the same stage), from
  wickets falling too quickly once the simulation leaves the real situation (tail, position tables).
* H4 Declarations and the follow-on: simulated sides declare more often or earlier, or enforce the follow-on more.
* H5 Fourth innings: simulated chases of big targets end too fast (all out) where real sides bat out time for a
  draw. Confirmed if, for targets of 300 and more, the actual draw share clearly exceeds the simulated one.
* H6 Time: the overs available are drawn correctly. Not retested (the conditions stream showed the time curve gives
  11.0% draws on actual overs needed).

Any fix is estimated on folds other than the one scored (or earlier folds only) and must lower the draw
calibration error and the three-way log loss without raising the two-way log loss by more than 0.005.
