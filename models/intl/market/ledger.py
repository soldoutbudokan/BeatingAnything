"""A forward record: what the published Schedule sheets said before each Test and ODI began, the market's price
and the result.

docs/models/<fmt>/data/schedule.json is rebuilt and committed twice a day, so the repository's history holds every
pre-match projection since 20 November 2026. Nothing in it was fitted or simulated after the match began, which no
backtest can say. For each fixture the ledger keeps the last committed projection that was built before the
scheduled start while ESPN still showed the match as not begun.

The projection is up to half a day old at the first ball, so it usually has neither the toss nor the XIs. When a
Test's projection was blended with Elo (models/intl/elo_blend.py), `elo_blend` holds the weight and `sim_p_A`,
`sim_p_B` the simulator's own chances; otherwise they equal `p_A`, `p_B`. The
market columns are the consensus at fixed times: for a Test 24 hours before the start and at the close, for an ODI
24 hours, 3 hours and 10 minutes before. The earlier ones give the market less than the model had, the later ones
more; neither is the same instant.

Versions are read from the local git history. A shallow clone (CI, a cloud session) asks GitHub through `gh`
instead. Each version is saved under data/raw/markets/ledger/ (ignored); data/markets/ledger.csv is tracked.

Usage: python -m models.intl.market.ledger fetch | build
"""
# %% imports
import json
import re
import subprocess
import sys

import numpy as np
import pandas as pd

from models.intl.config import ROOT
from models.intl.market import collect as c

RAW = ROOT / "data" / "raw" / "markets" / "ledger"
OUT = ROOT / "data" / "markets" / "ledger.csv"
PATH = "docs/models/{fmt}/data/schedule.json"
FORMATS = ("test", "odi")
MARKET_STATES = {"test": ("h24", "close"), "odi": ("h24", "pre_news", "post_toss")}
COLS = ["fmt", "match_id", "date", "A", "B", "start_utc", "built_utc", "hours_before", "version", "xi_A", "xi_B", "toss",
        "p_A", "p_B", "p_draw", "p_tie", "elo_blend", "sim_p_A", "sim_p_B", "winner", "result"]


# %% versions of the published sheet
def run(*cmd):
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=True).stdout


def repo():
    """owner/name of the origin remote."""
    return re.search(r"[:/]([^/:]+/[^/]+?)(?:\.git)?/?$", run("git", "remote", "get-url", "origin").strip()).group(1)


def versions(fmt):
    """[(sha, committed)] of every commit that changed the sheet, oldest first."""
    path = PATH.format(fmt=fmt)
    if run("git", "rev-parse", "--is-shallow-repository").strip() != "true":
        rows = [x.split() for x in run("git", "log", "--format=%H %cI", "--", path).splitlines()]
    else:
        rows, page = [], 1
        while True:
            got = json.loads(run("gh", "api", f"repos/{repo()}/commits?path={path}&per_page=100&page={page}"))
            rows += [(x["sha"], x["commit"]["committer"]["date"]) for x in got]
            if len(got) < 100:
                break
            page += 1
    return sorted(((sha, when) for sha, when in rows), key=lambda r: pd.Timestamp(r[1]))


def content(fmt, sha):
    """The sheet as committed at `sha`."""
    path = PATH.format(fmt=fmt)
    try:
        return json.loads(run("git", "show", f"{sha}:{path}"))
    except subprocess.CalledProcessError:   # the commit is beyond a shallow clone's history
        return json.loads(run("gh", "api", f"repos/{repo()}/contents/{path}?ref={sha}", "-H", "Accept: application/vnd.github.raw"))


def fetch():
    for fmt in FORMATS:
        n = 0
        for sha, when in versions(fmt):
            name = f"schedule_{pd.Timestamp(when).tz_convert('UTC'):%Y%m%dT%H%M%S}_{sha[:10]}"
            if (RAW / fmt / f"{name}.json.gz").exists():
                continue
            c.save(fmt, name, f"git:{sha}:{PATH.format(fmt=fmt)}", content(fmt, sha), root=RAW)
            n += 1
        print(f"{fmt}: {n} new versions, {len(list((RAW / fmt).glob('schedule_*.json.gz')))} saved")


# %% the last projection before each match
def projections(fmt, sheets=None):
    """One row per fixture: the latest sheet built before the scheduled start with the match still to begin.
    `sheets` is [(version, sheet)] oldest first (default: the saved versions)."""
    if sheets is None:
        sheets = [(f.name.split("_")[-1].split(".")[0], c.load(f)["payload"]) for f in sorted((RAW / fmt).glob("schedule_*.json.gz"))]
    best = {}
    for version, sheet in sheets:
        built = pd.Timestamp(sheet["generated_utc"])
        for fx in sheet.get("fixtures", []):
            pr = fx.get("proj")
            if not pr or fx.get("status") != "pre" or not fx.get("start_utc"):
                continue
            start = pd.Timestamp(fx["start_utc"])
            if built >= start or (fx["id"] in best and best[fx["id"]]["built_utc"] > built):
                continue
            xi = lambda s: ((fx.get("lineups") or {}).get(s) or {}).get("source")
            eb = pr.get("elo_blend") or {}
            sim = eb.get("simulator") or pr
            best[fx["id"]] = dict(fmt=fmt, match_id=str(fx["id"]), date=fx["date"], A=fx["A"], B=fx["B"], start_utc=start,
                                  built_utc=built, hours_before=round((start - built).total_seconds() / 3600, 1),
                                  version=version, xi_A=xi("A"), xi_B=xi("B"), toss=bool(fx.get("toss")),
                                  p_A=pr["p_A"], p_B=pr["p_B"], p_draw=pr.get("p_draw", 0.0), p_tie=pr.get("p_tie", 0.0),
                                  elo_blend=float(eb.get("weight", 0.0)), sim_p_A=sim["p_A"], sim_p_B=sim["p_B"])
    return pd.DataFrame(list(best.values()))


# %% results and markets
def results(fmt):
    f = ROOT / "data" / "processed" / "intl" / fmt / "matches.parquet"
    if not f.exists():
        return pd.DataFrame(columns=["match_id", "winner", "result"])
    d = pd.read_parquet(f, columns=["match_id", "winner", "result"])
    return d.assign(match_id=d.match_id.astype(str))


def market(fmt, led):
    """Consensus columns per match: m_<state> (P(A | decided) for a Test, P(A) + half a tie or no result for an ODI),
    m_<state>_n sources, and for a Test m_<state>_draw."""
    f = ROOT / "data" / "markets" / fmt / "prices.csv.gz"
    out = led[["match_id"]].copy()
    if not f.exists() or not len(led):
        return out
    if fmt == "test":
        from models.intl.market import prices as px, score
        con = score.consensus(score.orient(px.load_prices(None, f), led))
        for st in MARKET_STATES[fmt]:
            k = con[con.state == st].set_index("match_id")
            out[f"m_{st}"], out[f"m_{st}_draw"], out[f"m_{st}_n"] = (out.match_id.map(k[col]) for col in ("two", "pD", "feeds"))
        return out
    p = pd.read_csv(f, dtype={"match_id": str}).merge(led[["match_id", "A"]], on="match_id")
    p["pA"] = np.where(p.team1 == p.A, p.p_team1_half, 1 - p.p_team1_half)
    for st in MARKET_STATES[fmt]:
        g = p[p.state == st].groupby("match_id").pA
        out[f"m_{st}"], out[f"m_{st}_n"] = out.match_id.map(g.median()), out.match_id.map(g.size())
    return out


# %% the ledger
def ledger():
    parts = []
    for fmt in FORMATS:
        led = projections(fmt)
        if not len(led):
            continue
        led = led.merge(results(fmt), on="match_id", how="left")
        parts.append(led.merge(market(fmt, led), on="match_id", how="left"))
    d = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=COLS)
    return d[COLS + [x for x in d.columns if x not in COLS]].sort_values(["start_utc", "match_id"]).reset_index(drop=True)


def model_p(d, a="p_A", b="p_B"):
    """The model's number on the market's terms: P(A | decided) for a Test, P(A) + half a tie for an ODI."""
    pa, pb = d[a], d[b]
    return np.where(d.fmt == "test", pa / (pa + pb), pa + d.p_tie / 2)


def sim_p(d):
    """The simulator's own number before any Elo blend (the published one where there was none)."""
    return model_p(d, "sim_p_A", "sim_p_B") if "sim_p_A" in d else model_p(d)


def summary(d):
    """Log loss of the model and of each market state on the decided matches both have. With this few matches it
    is a record, not a test."""
    rows = []
    d = d.assign(model=model_p(d), sim=sim_p(d), y=np.where(d.winner == d.A, 1.0, np.where(d.winner == d.B, 0.0, np.nan)))
    ll = lambda p, y: float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())
    for fmt in FORMATS:
        k = d[(d.fmt == fmt) & d.y.notna()]
        for st in MARKET_STATES[fmt]:
            if f"m_{st}" not in k:
                continue
            j = k[k[f"m_{st}"].notna()]
            if len(j):
                rows.append(dict(fmt=fmt, market_state=st, matches=len(j), model=ll(j.model, j.y), simulator=ll(j.sim, j.y),
                                 market=ll(j[f"m_{st}"], j.y), coin=float(np.log(2))))
    return pd.DataFrame(rows)


def build():
    d = ledger()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT, index=False)
    done = d.result.notna()
    print(f"{OUT.name}: {len(d)} fixtures with a pre-match projection ({done.sum()} played)")
    for fmt in FORMATS:
        k = d[(d.fmt == fmt) & done]
        cols = ["match_id", "date", "A", "B", "hours_before", "p_A", "p_B", "p_draw", "winner"] + [x for x in k.columns if x.startswith("m_") and k[x].notna().any()]
        if len(k):
            print(k[cols].assign(model=model_p(k)).round(3).to_string(index=False))
    s = summary(d)
    if len(s):
        print(s.round(4).to_string(index=False))
    return d


# %% entry point
if __name__ == "__main__":
    {"fetch": fetch, "build": build}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: sys.exit(__doc__))()
