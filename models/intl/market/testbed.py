"""The cricket test bed: every match from SINCE on that a market priced and that the repository holds, by
competition, and every forecast in the repository that can be scored against those prices.

Tracker item BeatingAnything #2 asks for the model scored on every T20 and international match since January 2026
that Kalshi or Polymarket priced (Big Bash, SA20, ILT20, PSL, T20Is, CPL, MLC as well as the IPL, ODIs and Tests),
so that later fixes are judged on hundreds of matches instead of about 70. This module is the harness: `census()`
counts what is priced, `pairs()` collects the (forecast, market, result) rows that exist, `score()` grades them.

What it can read (all tracked files, no network):
  * data/markets/test/prices.csv.gz, data/markets/odi/prices.csv.gz, data/markets/ipl/prices.csv.gz: prices.
  * data/markets/odi/elo_vs_market.csv: results-only Elo for every priced ODI with the result (odi_score.py; Elo
    tuned on ODIs before July 2025, then updated on results only, so every 2026 forecast is out of sample).
  * data/markets/ledger.csv: the published Test and ODI projections, built before the start, with the result.
  * data/markets/starts.csv: ESPN series names for Tests and ODIs.
No T20 league other than the IPL has a price file, and no per-match forecast or result file exists for the IPL or
for the Tests' walk-forward (see reports/cricket-test-bed-2026-12-21.md for what each needs).

Each pair is scored two-way on decided matches: log loss and Brier score of the forecast and of the market's
consensus (median over sources) for the first side, and the paired difference forecast minus market with a 95%
bootstrap interval over matches. Positive means the forecast lost to the market.

python -m models.intl.market.testbed       (prints the census and the scores; writes data/markets/testbed.csv)
"""
# %% imports
import numpy as np
import pandas as pd

from models.intl.config import ROOT

MARKETS = ROOT / "data" / "markets"
OUT = MARKETS / "testbed.csv"
SINCE = "2026-01-01"
N_BOOT = 10000
MIN_BOOT = 5
# the competitions the tracker item names, in its order, with the price file that would hold each
WANTED = {"Big Bash League": None, "SA20": None, "ILT20": None, "Pakistan Super League": None,
          "T20 Internationals": None, "Caribbean Premier League": None, "Major League Cricket": None,
          "Indian Premier League": "ipl/prices.csv.gz", "ODIs": "odi/prices.csv.gz", "Tests": "test/prices.csv.gz"}
PREDICTION = ("kalshi", "polymarket")


# %% census
def _since(d, col="start", since=SINCE):
    d = d.assign(**{col: pd.to_datetime(d[col], utc=True)})
    return d[d[col] >= pd.Timestamp(since, tz="UTC")]


def priced(since=SINCE, root=MARKETS):
    """One row per priced match from `since`: competition, key, start, the sources that priced it."""
    rows = []
    for comp, f in WANTED.items():
        if f is None or not (root / f).exists():
            continue
        p = _since(pd.read_csv(root / f, dtype={"match_id": str, "market_id": str}), since=since)
        if comp == "Indian Premier League":   # one row per side per source: a match is the pair of sides on a day
            p = p.assign(match_id=[f"{min(a, b)} v {max(a, b)} {s.date()}" for a, b, s in zip(p.team, p.opponent, p.start)])
        g = p.groupby("match_id").agg(start=("start", "min"), sources=("source", lambda s: ",".join(sorted(set(s)))))
        rows.append(g.reset_index().assign(competition=comp))
    cols = ["competition", "match_id", "start", "sources"]
    return pd.concat(rows, ignore_index=True)[cols] if rows else pd.DataFrame(columns=cols)


def census(since=SINCE, root=MARKETS):
    """Per competition the tracker names: matches priced by any source, by Kalshi or Polymarket, and by a bookmaker."""
    p = priced(since, root)
    pm = p.sources.str.split(",").map(lambda s: any(x in PREDICTION for x in s))
    bk = p.sources.str.split(",").map(lambda s: any(x not in PREDICTION for x in s))
    out = pd.DataFrame({"competition": list(WANTED)})
    for name, k in (("priced", p.index == p.index), ("kalshi_or_polymarket", pm), ("bookmaker", bk)):
        out[name] = out.competition.map(p[k].groupby("competition").size()).fillna(0).astype(int)
    return out


# %% forecasts beside the market
def _elo_odis(root=MARKETS):
    """Results-only Elo against the consensus three hours before the start (the ODI benchmark's headline state)."""
    e = pd.read_csv(root / "odi" / "elo_vs_market.csv", dtype={"match_id": str})
    e = e[(e.result == "win") & e.elo_team1.notna() & e.m_pre_news.notna()]
    return pd.DataFrame(dict(competition="ODIs", forecaster="Elo (results only)", market_state="pre_news",
                             match_id=e.match_id, date=e.date, p=e.elo_team1, market=e.m_pre_news,
                             y=(e.winner == e.team1).astype(float)))


def _ledger(root=MARKETS):
    """The published projection against the consensus at the state nearest its build time (ODI: three hours out,
    Test: the close; usually later than the projection, which favours the market)."""
    d = pd.read_csv(root / "ledger.csv", dtype={"match_id": str})
    d = d[d.winner.notna() & (d.result == "win")]
    rows = []
    for fmt, comp, st in (("odi", "ODIs", "m_pre_news"), ("test", "Tests", "m_close")):
        k = d[(d.fmt == fmt) & d[st].notna()] if st in d else d.iloc[:0]
        p = k.p_A / (k.p_A + k.p_B) if fmt == "test" else k.p_A + k.p_tie / 2
        rows.append(pd.DataFrame(dict(competition=comp, forecaster="published projection", market_state=st[2:],
                                      match_id=k.match_id, date=k.date, p=p, market=k[st],
                                      y=(k.winner == k.A).astype(float))))
    return pd.concat(rows, ignore_index=True)


def pairs(since=SINCE, root=MARKETS):
    """Every decided match from `since` with a forecast, the market's consensus and the result."""
    d = pd.concat([_elo_odis(root), _ledger(root)], ignore_index=True)
    return d[pd.to_datetime(d.date) >= pd.Timestamp(since)].sort_values(["competition", "forecaster", "date"]).reset_index(drop=True)


# %% score
def logloss(p, y):
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def brier(p, y):
    return (np.asarray(p, float) - y) ** 2


def boot_mean(d, n=N_BOOT, seed=0):
    """(mean, lo, hi) with a 95% bootstrap interval over the elements (no interval under MIN_BOOT of them)."""
    d = np.asarray(d, float)
    if len(d) < MIN_BOOT:
        return float(d.mean()) if len(d) else np.nan, np.nan, np.nan
    b = d[np.random.default_rng(seed).integers(0, len(d), (n, len(d)))].mean(1)
    return float(d.mean()), *map(float, np.percentile(b, [2.5, 97.5]))


def score(d, n_boot=N_BOOT):
    """Per competition and forecaster: matches, log loss and Brier of forecast and market, forecast minus market."""
    rows = []
    for (comp, fc, st), x in d.groupby(["competition", "forecaster", "market_state"], sort=False):
        y = x.y.to_numpy()
        lf, lm, bf, bm = logloss(x.p, y), logloss(x.market, y), brier(x.p, y), brier(x.market, y)
        rows.append(dict(competition=comp, forecaster=fc, market_state=st, matches=len(x),
                         first=x.date.min(), last=x.date.max(), ll_forecast=lf.mean(), ll_market=lm.mean(),
                         **dict(zip(("ll_gap", "ll_lo", "ll_hi"), boot_mean(lf - lm, n_boot))),
                         brier_forecast=bf.mean(), brier_market=bm.mean(),
                         **dict(zip(("brier_gap", "brier_lo", "brier_hi"), boot_mean(bf - bm, n_boot)))))
    return pd.DataFrame(rows)


def by_series(d, root=MARKETS):
    """Scored matches per ESPN series name (ODIs and Tests)."""
    s = pd.read_csv(root / "starts.csv", dtype={"match_id": str})
    return (d.merge(s[["match_id", "league"]], on="match_id", how="left").fillna({"league": "(no ESPN series)"})
             .groupby(["competition", "forecaster", "league"]).size().rename("matches").reset_index())


def main():
    c = census()
    print(f"Priced matches from {SINCE} in the repository\n{c.to_string(index=False)}\n")
    d = pairs()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT, index=False)
    s = score(d)
    with pd.option_context("display.width", 200):
        print(s.round(4).to_string(index=False), "\n")
        print(by_series(d).to_string(index=False))
    return c, d, s


# %% entry point
if __name__ == "__main__":
    main()
