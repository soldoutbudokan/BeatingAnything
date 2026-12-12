"""Command line for the strength stream (stage 2, on a variant's frozen fold fits).

    python -m models.intl.strength residuals VARIANT       held-out and in-sample innings residual tables (cached)
    python -m models.intl.strength diag VARIANT [SIM]      the four hypothesis tests and the team view
    python -m models.intl.strength grid VARIANT            offset settings scored leave one fold out
    python -m models.intl.strength build VARIANT [--prefix s7f]   per-match simulator options of every candidate
    python -m models.intl.strength score VARIANT SIM [SIM ...] [--ref SIM]
"""
# %% imports
import argparse
import sys

import pandas as pd

from models.intl.strength import build, data, diag, offsets, score

pd.set_option("display.width", 250)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m models.intl.strength")
    ap.add_argument("cmd", choices=["residuals", "diag", "grid", "build", "score"])
    ap.add_argument("variant")
    ap.add_argument("sims", nargs="*")
    ap.add_argument("--ref")
    ap.add_argument("--prefix", default="s7f")
    a = ap.parse_args(argv)
    v = a.variant
    if a.cmd == "residuals":
        data.held_out(v)
        data.in_sample(v, 24)
    elif a.cmd == "diag":
        t, _ = diag.test_thin(v)
        print("(a) thin records: side residual (log runs per wicket) and squared standardised residual on thin shares")
        print(t.round(3).to_string(index=False))
        print(t.attrs["share"].round(2).to_string())
        print("\n(b) home scale from residuals (1 = the model's edge): held-out, and in-sample 24 months before each cut")
        print(diag.home_scales(v).round(2).to_string(index=False))
        print("\n(c) persistence: later side residual on the earlier one, same team and role, by gap")
        print(diag.persistence(v).round(3).to_string(index=False))
        print("\n(d) margin ratings against the win/loss Elo (tuned 2008 to mid-2022, scored on the held-out decided Tests)")
        print(diag.margin_vs_win().round(4).to_string(index=False))
        sim = a.sims[0] if a.sims else "base"
        print(f"\nteam view ({sim}): decided matches, wins, expected wins (model scaled leave one fold out; Elo), mean disagreement")
        print(diag.team_view(v, sim).round(2).to_string(index=False))
        print(f"\nmatches by thin-record share of the XIs ({sim})")
        print(diag.thin_terciles(v, sim).round(3).to_string(index=False))
        print(f"\nthe model's gap split into team level, home and the match's own part ({sim}); lead and win regressions")
        print(diag.decompose(v, sim).round(3).to_string(index=False))
        t, _ = diag.levels_vs_elo(v, sim)
        print(f"\nthe model's team levels against Elo at each cut-off ({sim})")
        print(t.round(3).to_string(index=False))
    elif a.cmd == "grid":
        held, ins, m = data.held_out(v), data.in_sample(v, 24), build.match_dates()
        fold_of = held.drop_duplicates("match_id").set_index("match_id")["fold"]
        sc = offsets.grid_scores(held, ins, m)
        g, picks = offsets.lofo_pick(sc, fold_of)
        print(sc.sum().sort_values(ascending=False).round(1).to_string())
        print(f"leave-one-fold-out gain {g.sum():.1f}; picks {picks}")
    elif a.cmd == "build":
        build.build(v, a.prefix)
    elif a.cmd == "score":
        score.show(v, a.sims, a.ref)


if __name__ == "__main__":
    main(sys.argv[1:])
