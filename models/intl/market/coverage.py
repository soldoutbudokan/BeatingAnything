"""Coverage of the captured Test markets: listed events, usable pre-match prices, overlap with the backtest window,
liquidity, agreement between sources, and the current price of upcoming Tests. Prints markdown for the report.

python -m models.intl.market.coverage
"""
# %% imports
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from models.intl.market.collect import RAW, load, nation, oddspapi_upcoming, poly_test, sides
from models.intl.market.prices import OUT, all_markets, fixtures, key, load_prices

WINDOW = (pd.Timestamp("2023-01-01"), pd.Timestamp("2026-11-30"))   # the walk-forward backtest's matches


def md(d):
    d = d.reset_index() if not isinstance(d.index, pd.RangeIndex) else d
    cols = [str(c) for c in d.columns]
    rows = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in d.itertuples(index=False):
        rows.append("| " + " | ".join("" if pd.isna(x) else (f"{x:.3f}" if isinstance(x, float) else str(x)) for x in r) + " |")
    return "\n".join(rows)


# %% listed events per source (with or without usable prices)


def listed():
    """Every men's Test market each source lists: source, market_id, a, b, start, has_history."""
    rows = []
    for m in all_markets():
        rows.append(dict(source=m["source"], market_id=m["market_id"], a=m["a"], b=m["b"], start=m["start"],
                         structure=m["structure"], has_history=all(len(v) for v in m["legs"].values()) and bool(m["legs"])))
        first = [v["ts"].min() for v in m["legs"].values() if len(v)]
        rows[-1]["open_h"] = (m["start"] - max(first)).total_seconds() / 3600 if first and pd.notna(m["start"]) else np.nan
    seen = {(r["source"], r["market_id"]) for r in rows}
    for p in sorted((RAW / "polymarket").glob("event_*.json.gz")):   # events without any price history
        rec = load(p)["payload"]
        t = poly_test(rec["event"])
        if t and ("polymarket", str(rec["event"]["id"])) not in seen:
            rows.append(dict(source="polymarket", market_id=str(rec["event"]["id"]), a=t[0], b=t[1],
                             start=pd.Timestamp(rec["start"]) if rec["start"] else pd.NaT, structure=t[2],
                             has_history=False, volume=float(rec["event"].get("volume") or 0)))
    return pd.DataFrame(rows)


# %% report


def main():
    fx = fixtures()
    lst = listed()
    lst["match_id"] = [getattr(key(dict(r), fx), "match_id", None) if pd.notna(r["start"]) else None
                       for r in lst.to_dict("records")]
    lst["year"] = lst["start"].dt.year
    print("## Listed men's Test markets by source and year (any price history or not)\n")
    print(md(lst.pivot_table(index="source", columns="year", values="market_id", aggfunc="count", fill_value=0)))
    print("\nwith price history captured:\n")
    print(md(lst[lst["has_history"]].pivot_table(index="source", columns="year", values="market_id", aggfunc="count",
                                                  fill_value=0)))
    print("\nhours between the first two-sided record and the scheduled start (median, min, max):\n")
    print(md(lst[lst["has_history"]].groupby("source")["open_h"].agg(["median", "min", "max"])))
    um = lst[lst["match_id"].isna()]
    print(f"\n## Unmatched to cricsheet ({len(um)})\n")
    print(md(um[["source", "market_id", "a", "b", "start"]].sort_values("start")))

    t = load_prices(None)
    t["year"] = t["start"].dt.year
    print("\n## Usable prices: matches by source, state and year\n")
    print(md(t.pivot_table(index=["source", "state"], columns="year", values="match_id", aggfunc="nunique", fill_value=0)))
    d = t.merge(fx[["match_id", "date"]], on="match_id")
    inw = d[(d["date"] >= WINDOW[0]) & (d["date"] <= WINDOW[1])]
    print(f"\n## In the backtest window {WINDOW[0].date()} to {WINDOW[1].date()}\n")
    print(md(inw.groupby(["state", "source"])["match_id"].nunique().unstack(fill_value=0)))
    for st in ("close", "h24"):
        print(f"any source at {st}: {inw[inw['state'] == st]['match_id'].nunique()} matches; with a two-way price: "
              f"{inw[(inw['state'] == st) & inw['p_team1_two_way'].notna()]['match_id'].nunique()}; with a draw price: "
              f"{inw[(inw['state'] == st) & inw['p_draw'].notna()]['match_id'].nunique()}")
    n_window = fx[(fx["date"] >= WINDOW[0]) & (fx["date"] <= WINDOW[1]) & fx["result"].notna()]["match_id"].nunique()
    print(f"cricsheet Tests in the window: {n_window}")

    c = t[t["state"] == "close"]
    print("\n## Liquidity at the close (medians)\n")
    print(md(c.groupby("source").agg(n=("match_id", "nunique"), age_min=("age_min", "median"),
                                     spread=("spread", "median"), overround=("overround", "median"),
                                     liquidity=("liquidity", "median"), volume_total=("volume_total", "median"))))
    print("\nliquidity: kalshi = contracts traded in the captured window (from 25 hours or more before the start) up to the price time; pinnacle = max stake at the price; "
          "betfair = size at the best back price (smaller side); polymarket = event volume in USD over its whole life")

    print("\n## Agreement at the close: mean absolute gap in the two-way price, matches priced by both\n")
    w = c.pivot_table(index="match_id", columns="source", values="p_team1_two_way")
    rows = []
    for i, a in enumerate(w.columns):
        for b in w.columns[i + 1:]:
            x = w[[a, b]].dropna()
            if len(x):
                rows.append(dict(pair=f"{a} - {b}", n=len(x), mean_abs_gap=float((x[a] - x[b]).abs().mean()),
                                 max_abs_gap=float((x[a] - x[b]).abs().max())))
    print(md(pd.DataFrame(rows)))
    h = c[c["p_team1_half"].notna() & c["p_team1_two_way"].isna()]
    print(f"\nhalf-draw-only prices (Kalshi two-contract events, May to early July 2026): "
          f"{h['match_id'].nunique()}")


if __name__ == "__main__":
    main()
