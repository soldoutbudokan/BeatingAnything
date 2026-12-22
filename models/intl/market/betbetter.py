"""A second set of ODI closing odds: Bet Better's table of closing prices beside results.

    python -m models.intl.market.betbetter PATH/cricket_2023_2026_closing_prices_vs_results.csv

Source: Edward Glush (Bet Better), "Closing odds vs results across 14 sports leagues, 2021-2026", Mendeley Data 1
(2026), doi 10.17632/5mygfmbjsj.1, CC BY 4.0. The site shows programs a browser check, so a person downloads the file.
Its cricket table covers ODIs, T20Is and The Hundred from 2023: one row a match, the home side's closing chance with
each bookmaker's margin removed and three or more bookmakers averaged.

The command keys the rows to the ODI walk-forward (data/backtest/odi/forecasts.csv), prints the tests declared in
reports/cricket-odi-closing-odds-declaration-2026-12-21.md, and writes data/markets/odi/betbetter.csv (the keyed
prices) and data/backtest/odi/betbetter.json.
"""
# %% imports
import json
import re
import sys

import numpy as np
import pandas as pd

from models.intl.backtest import odi
from models.intl.backtest.scoring import logit
from models.intl.config import ROOT

FORECASTS = ROOT / "data" / "backtest" / "odi" / "forecasts.csv"
MATCHES = ROOT / "data" / "processed" / "intl" / "odi" / "matches.parquet"
KEYED = ROOT / "data" / "markets" / "odi" / "betbetter.csv"
OUT = ROOT / "data" / "backtest" / "odi" / "betbetter.json"
COLUMNS = ["date_utc", "home_team", "away_team", "home_no_vig_close_prob", "home_won", "home_score", "away_score", "n_books"]
NAMES = {"usa": "United States of America", "united states": "United States of America", "uae": "United Arab Emirates",
         "png": "Papua New Guinea", "the netherlands": "Netherlands", "holland": "Netherlands"}
SCORE_SLACK = 2                            # runs by which a total may differ between two scorecards
MIN_CORR, MAX_GAP, MIN_OVERLAP = 0.9, 0.05, 10   # the file is used only if it agrees this well with prices in hand


# %% read and key
def side(name):
    s = re.sub(r"\s+", " ", str(name)).strip()
    return NAMES.get(s.lower(), s)


def runs(x):
    """The runs in 311, 311.0 or '311/5'; NaN if there are none."""
    m = re.match(r"\s*(\d+)", str(x))
    return float(m[1]) if m else np.nan


def read(path):
    d = pd.read_csv(path)
    missing = [c for c in COLUMNS if c not in d]
    if missing:
        raise ValueError(f"the file has no {missing}: columns are {list(d.columns)}")
    d["day"] = pd.to_datetime(d["date_utc"], utc=True).dt.tz_localize(None).dt.normalize()
    d["home"], d["away"] = d["home_team"].map(side), d["away_team"].map(side)
    d["home_runs"], d["away_runs"] = d["home_score"].map(runs), d["away_score"].map(runs)
    d["p_home"] = pd.to_numeric(d["home_no_vig_close_prob"])
    if d["p_home"].max() > 1:              # quoted in per cent
        d["p_home"] /= 100
    return d


def cricsheet_totals(m):
    """match_id -> {side: runs} from the innings of matches.parquet (super overs are not among them)."""
    return {str(r.match_id): pd.DataFrame(json.loads(r.innings)).groupby("team")["runs"].sum().to_dict() for r in m.itertuples()}


def key(rows, fc, totals):
    """(keyed, rejected). A row belongs to a held-out ODI when the two sides are the same, the day is within one of
    Cricsheet's (it is given in UTC), both totals agree and so does the winner. A T20I of the same tour fails on the
    totals; a row without both totals is turned away, since nothing else tells the two apart."""
    keyed, rejected = [], []
    pairs = [frozenset(x) for x in zip(rows["home"], rows["away"])]
    for r in fc.itertuples():
        k = [i for i, p in enumerate(pairs) if p == frozenset((r.A, r.B))]
        c = rows.iloc[k]
        c = c[(c["day"] - pd.Timestamp(r.date)).abs() <= pd.Timedelta(days=1)]
        fits, why = [], None
        for x in c.itertuples():
            flip = x.home != r.A
            y = np.nan if pd.isna(x.home_won) else (1 - float(x.home_won) if flip else float(x.home_won))
            mine, t = (x.away_runs, x.home_runs) if flip else (x.home_runs, x.away_runs), totals.get(str(r.match_id), {})
            if not np.isfinite(mine).all():
                why = "no totals"
            elif any(abs(a - t.get(s, -99)) > SCORE_SLACK for a, s in zip(mine, (r.A, r.B))):
                why = "totals"
            elif r.y != 0.5 and y != r.y:
                why = "winner"
            else:
                fits.append(dict(match_id=str(r.match_id), date=str(r.date)[:10], A=r.A, B=r.B, p_close_A=1 - x.p_home if flip else x.p_home,
                                 n_books=int(x.n_books), day_utc=str(x.day)[:10]))
        if len(fits) == 1:
            keyed += fits
        elif len(fits) > 1 or why:
            rejected.append(dict(match_id=str(r.match_id), date=str(r.date)[:10], A=r.A, B=r.B, why="two rows fit" if fits else why))
    return pd.DataFrame(keyed), pd.DataFrame(rejected, columns=["match_id", "date", "A", "B", "why"])


def strangers(rows, fc):
    """The file's side names that no held-out forecast uses, with their row counts: a spelling to add to NAMES, a side
    with no ODI here, or another competition."""
    n = pd.concat([rows["home"], rows["away"]]).value_counts()
    return n[~n.index.isin(set(fc["A"]) | set(fc["B"]))].to_dict()


# %% the declared tests
def agreement(d):
    """The closing chance against the Kalshi and Polymarket price ten minutes before the start, where both exist. It has
    to be close to that price, and closer to it than to the price a day before: a stale price passes the first test."""
    x = d.dropna(subset=["p_close_A", "mkt_post_toss_any"])
    out = dict(n=int(len(x)), usable=True)
    if len(x) < 3:
        return out
    gap, r = float((x["p_close_A"] - x["mkt_post_toss_any"]).abs().median()), float(x[["p_close_A", "mkt_post_toss_any"]].corr().iloc[0, 1])
    b = x.dropna(subset=["mkt_h24"])
    ten, day = (float((b["p_close_A"] - b[c]).abs().median()) for c in ("mkt_post_toss_any", "mkt_h24"))
    out.update(median_gap=gap, corr=r, n_day=int(len(b)), gap_ten_minutes=ten, gap_a_day_before=day)
    if len(x) >= MIN_OVERLAP:
        out["usable"] = bool(r >= MIN_CORR and gap <= MAX_GAP and (len(b) < MIN_OVERLAP or ten < day))
    return out


def market_weight(p_model, p_market, y, n_boot=10000, seed=0, iters=40):
    """The weight on the model that loses least when its log odds are mixed with the price's, (1 - w) * price + w *
    model, with a 95% interval from resampling matches. 0: the model adds nothing to the price. Ties are left out."""
    y = np.asarray(y, float)
    k = y != 0.5
    turn = np.where(y[k] == 1, 1.0, -1.0)
    o = turn * logit(np.asarray(p_market, float)[k])
    s = turn * logit(np.asarray(p_model, float)[k]) - o
    n = len(o)
    c = np.vstack([np.ones(n), np.random.default_rng(seed).multinomial(n, np.full(n, 1 / n), size=n_boot)])
    w = np.zeros(len(c))
    for _ in range(iters):
        q = 1 / (1 + np.exp(-(o + np.outer(w, s))))
        w = np.clip(w + (c * (1 - q) * s).sum(1) / np.maximum((c * q * (1 - q) * s ** 2).sum(1), 1e-9), -10, 10)
    lo, hi = np.percentile(w[1:], [2.5, 97.5])
    return dict(n=int(n), weight=float(w[0]), lo=float(lo), hi=float(hi))


def tests(d, n_boot=10000):
    """d: the walk-forward's forecasts with p_close_A. Every difference is paired by match."""
    year = d["date"].astype(str).str[:4]                       # a series here: the same two sides in the same year
    d = d.assign(series=odi.series_key(d.assign(event=year, season="")), pool=d["p_close_A"].fillna(d["mkt_post_toss_any"]))
    out = {"agreement": agreement(d), "matches": {}, "loss": {}, "diff": {}, "weight": {}}
    for name, col in (("closing", "p_close_A"), ("pooled", "pool")):
        x = d.dropna(subset=[col])
        if not len(x):
            continue
        y, g = x["y"].to_numpy(float), x["series"].to_numpy()
        P = {"model, toss known": x["f_toss"], "model, before the toss": x["f_pre"], "Elo": x["elo_A"],
             "blend": odi.blend(x["f_toss"].to_numpy(), x["elo_A"].to_numpy()), "held-out shocks": x["f_toss_shock"],
             "projected plans": x["f_toss_proj"], "coin": np.full(len(x), 0.5)}
        L, m = {k: odi.ll_each(np.asarray(v, float), y) for k, v in P.items()}, odi.ll_each(x[col].to_numpy(float), y)
        out["matches"][name] = int(len(x))
        out["loss"][name] = {**{k: float(v.mean()) for k, v in L.items()}, "price": float(m.mean())}
        out["diff"][name] = [odi.diff_row(f"{k} minus price", v, m, g, n_boot) for k, v in L.items()]
        out["weight"][name] = {k: market_weight(P[k], x[col], y, n_boot) for k in ("model, toss known", "Elo", "projected plans", "coin")}
    return out


# %% run
def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        raise SystemExit(__doc__)
    fc = pd.read_csv(FORECASTS, dtype={"match_id": str})
    m = pd.read_parquet(MATCHES)
    rows = read(argv[0])
    keyed, rejected = key(rows, fc, cricsheet_totals(m[m["match_id"].astype(str).isin(fc["match_id"])]))
    print(f"{len(keyed)} of {len(fc)} held-out ODIs have a row; {len(rejected)} more were turned away:", rejected["why"].value_counts().to_dict())
    print("names in the file that no forecast uses:", strangers(rows, fc))
    if not len(keyed):
        raise SystemExit("nothing to score")
    d = fc.merge(keyed[["match_id", "p_close_A", "n_books"]], on="match_id", how="left")
    a = agreement(d)                       # before any result is read against the file's prices
    print("against prices in hand:", a)
    if not a["usable"]:
        raise SystemExit("The file does not agree with the prices in hand, so it is not used: nothing scored, nothing written.")
    out = tests(d)
    out["rejected"] = rejected.to_dict(orient="records")
    keyed.to_csv(KEYED, index=False)
    OUT.write_text(json.dumps(out, indent=1, default=float) + "\n")
    for name in out["diff"]:
        print(f"\n{name}: {out['matches'][name]} ODIs", {k: round(v, 4) for k, v in out["loss"][name].items()})
        print(pd.DataFrame(out["diff"][name]).round(4).to_string(index=False))
        print("weight on the forecast beside the price:", {k: {a: round(b, 3) for a, b in v.items()} for k, v in out["weight"][name].items()})


if __name__ == "__main__":
    main()
