"""Score the live IPL design's walk-forward forecasts of 2025 against Polymarket's traded prices.

    python -m models.ipl.market.poly_2025        prints the tables; writes data/backtest/ipl/poly_2025.json

Declared in reports/cricket-ipl-polymarket-2025-2026-12-30.md before the run. Forecasts: data/backtest/two_ways/ipl.csv (the
design on the site, fitted on deliveries before the season; `known_toss` has the elevens and the toss, `guessed` neither) and,
as context, the design it replaced (`old_p_team1` in data/backtest/ipl/sized_matches.csv). Prices: data/markets/poly_trades
(models/intl/market/poly_trades.py). Decided matches only.
"""
# %% imports
import json

import numpy as np
import pandas as pd

from models.intl.market.betbetter import market_weight
from models.ipl.config import ROOT
from models.ipl.market.walkforward_score import calibration, log_loss, paired

FORECASTS = ROOT / "data" / "backtest" / "two_ways" / "ipl.csv"
OLD = ROOT / "data" / "backtest" / "ipl" / "sized_matches.csv"
PRICES = ROOT / "data" / "markets" / "poly_trades" / "prices.csv.gz"
OUT = ROOT / "data" / "backtest" / "ipl" / "poly_2025.json"
SEASON = 2025
FAIR = {"post_toss": "known_toss", "pre_news": "guessed"}      # the forecast that knows what the price at that state knows


def frame(fc, old, prices, state):
    """One row per decided match with a price at `state`: y, price, model, old. After the toss a price must have traded after it."""
    p = prices[(prices["fmt"] == "ipl") & (prices["state"] == state)]
    if state == "post_toss":
        p = p[p["after_toss"].astype(bool)]
    o = old[old["state"] == state][["match_id", "team1", "old_p_team1"]].rename(columns={"team1": "old_team1"})
    d = fc[(fc["fold"] == SEASON) & fc["y"].isin([0, 1])].merge(
        p[["match_id", "team1", "team2", "p_team1", "market_won", "usd"]], on="match_id", suffixes=("", "_px"), validate="1:1")
    d = d.merge(o, on="match_id", how="left")
    same = d["team1"] == d["team1_px"]
    if not (same | ((d["team1"] == d["team2_px"]) & (d["team2"] == d["team1_px"]))).all():
        raise RuntimeError("a price is keyed to other sides than the forecast")
    if (d["market_won"] != np.where(d["y"] == 1, d["team1"], d["team2"])).any():
        raise RuntimeError("a market paid another side than the one that won")
    return pd.DataFrame(dict(match_id=d["match_id"], date=d["date"], y=d["y"], price=np.where(same, d["p_team1"], 1 - d["p_team1"]),
                             model=d[FAIR[state]], old=np.where(d["old_team1"] == d["team1"], d["old_p_team1"], 1 - d["old_p_team1"]),
                             usd=d["usd"])).dropna(subset=["model"]).reset_index(drop=True)


def score(d):
    y = d["y"].to_numpy(float)
    ll = {k: log_loss(d[k], y) for k in ("price", "model", "old")} | {"coin": np.full(len(d), np.log(2))}
    return dict(matches=len(d), log_loss={k: float(v.mean()) for k, v in ll.items()},
                model_minus_price=paired(ll["model"], ll["price"]), model_minus_coin=paired(ll["model"], ll["coin"]),
                price_minus_coin=paired(ll["price"], ll["coin"]), old_minus_price=paired(ll["old"], ll["price"]),
                weight_beside_price=market_weight(d["model"], d["price"], y),
                slope={k: calibration(d[k], y) for k in ("price", "model")},
                mean_gap=float((d["model"] - d["price"]).abs().mean()), corr=float(np.corrcoef(d["model"], d["price"])[0, 1]))


def main():
    fc, old, px = (pd.read_csv(f, dtype={"match_id": str}) for f in (FORECASTS, OLD, PRICES))
    out = {s: score(frame(fc, old, px, s)) for s in FAIR}
    OUT.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
