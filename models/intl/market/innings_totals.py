"""Kalshi Test innings-total markets (series KXTESTINNINGTOTAL) as a check on the simulator's run distributions.

On 2026-12-21 the series exists and lists nothing: no event under any status, no live or historical market, traded
volume zero. So the table this writes is empty today. The collector, the parser and the scoring are in place for
the day Kalshi lists one; the parser is built on Kalshi's cricket team-total contracts that do exist
(KXIPLTEAMTOTAL, KXT20TEAMTOTAL: binary, `strike_type` "greater", `floor_strike` at x.5, "<team> over 229.5 runs
scored") and on the series title "Test Cricket Innings Total Runs".

What a contract settles on is read from the contract itself, never assumed:
  team       the side named in the yes sub-title or the rules ("total runs scored by <team> is above ...")
  innings    "first innings" / "1st innings" ... in the title, sub-title or rules; none found is flagged and unscored
  scope      "team" (that side's nth innings) or "match" (the nth innings of the match, whoever bats)
  threshold  floor_strike ("greater") or cap_strike ("less")
  result     1 / 0 from `result`; a settlement between 0 and 1 (abandonment, "fair market price") is void

Raw responses are saved verbatim with their fetch time under data/raw/markets/innings_totals/<series>/ : the event
list, one file per event (its markets) and one per contract (its one-minute candles). A run that is cut off or
rate-limited resumes where it stopped: files already held are not asked for again.

The declared comparison is in reports/cricket-test-innings-totals-declaration-2026-12-21.md.

python -m models.intl.market.innings_totals collect [--series=KXTESTINNINGTOTAL] [--limit=N] [--refresh]
python -m models.intl.market.innings_totals build        (data/markets/test/innings_totals.csv)
python -m models.intl.market.innings_totals score
"""
# %% imports
import math
import re
import sys
import time
import urllib.error
from datetime import timedelta

import numpy as np
import pandas as pd

from models.intl.config import ROOT
from models.intl.market import collect as c

SERIES = "KXTESTINNINGTOTAL"
RAW = ROOT / "data" / "raw" / "markets" / "innings_totals"
OUT = ROOT / "data" / "markets" / "test" / "innings_totals.csv"
BACKTEST = ROOT / "data" / "processed" / "intl" / "backtest" / "adopted"
SHEETS = ROOT / "data" / "raw" / "markets" / "ledger" / "test"
PRE = 30 * 3600            # candles kept from this long before the start (the price is read 3 hours before it and
POST = 3600                # may be up to 24 hours old) to this long after
LEAD = timedelta(hours=3)  # the price is read this long before the start: before the toss
MAX_AGE = timedelta(hours=24)
MAX_SPREAD = 0.10
MIN_TESTS = 20             # fewer Tests with a scored contract than this is a record, not a test
LEVELS = (0.05, 0.25, 0.5, 0.75, 0.95)   # the quantiles the simulator stores (sim.js t1_q)
CLIP = 0.01
COLS = ["series", "event_ticker", "ticker", "title", "a", "b", "team_raw", "team", "scope", "innings", "threshold",
        "direction", "market_start_utc", "match_id", "start_utc", "status", "result", "settle_value", "over", "volume",
        "p_h3", "spread_h3", "age_h3_min", "p_close", "spread_close", "note"]
ORDINAL = {"1st": 1, "first": 1, "2nd": 2, "second": 2, "3rd": 3, "third": 3, "4th": 4, "fourth": 4}


# %% collector: events -> markets per event -> candles per contract, each saved once
def _held(path, refresh):
    return path.exists() and not refresh


def events(series=SERIES, refresh=False, raw=None):
    """Every event of the series under every status filter. The list is reused for six hours."""
    d = (raw or RAW) / series
    p = d / "events.json.gz"
    if p.exists() and not refresh and time.time() - p.stat().st_mtime < 6 * 3600:
        return c.load(p)["payload"]
    ev = c.kalshi_events([series])
    c.save(series, "events", f"{c.KALSHI}/events?series_ticker={series} (no status, settled, closed, open, unopened)", ev,
           root=raw or RAW)
    return ev


def event_markets(ev, series=SERIES, refresh=False, raw=None):
    """The contracts of one event, live or from the historical tier. Saved once all are settled; before that the
    file is rewritten on each run so that the settlement is picked up."""
    et = ev["event_ticker"]
    p = (raw or RAW) / series / f"event_{et}.json.gz"
    if _held(p, refresh) and c.load(p)["payload"]["settled"]:
        return c.load(p)["payload"]
    live = c.get(f"{c.KALSHI}/markets", {"event_ticker": et, "limit": 200}).get("markets", [])
    hist = [] if live else c.get(f"{c.KALSHI}/historical/markets", {"event_ticker": et, "limit": 200}).get("markets", [])
    mks = live or hist
    rec = {"event": ev, "historical": bool(hist), "markets": mks,
           "settled": bool(mks) and all(m.get("status") in ("finalized", "settled") for m in mks)}
    c.save(series, f"event_{et}", f"{c.KALSHI}/{'historical/' if hist else ''}markets?event_ticker={et}", rec, root=raw or RAW)
    return rec


def candle_window(ev, mk, now=None):
    """(from, to) in epoch seconds: PRE before the scheduled start to POST after it, inside the contract's life."""
    start = c.kalshi_start(ev, mk)
    close = c.epoch(mk["close_time"])
    end = min(close, int(now or time.time()), int(start.timestamp()) + POST if start else close)
    return max(c.epoch(mk["open_time"]), end - PRE - POST), end


def market_candles(ev, mk, historical, series=SERIES, refresh=False, raw=None):
    """One-minute candles of one contract around the start. Saved once the start has passed (they do not change
    after that); a contract whose match has not begun is fetched again on the next run."""
    p = (raw or RAW) / series / f"candles_{mk['ticker']}.json.gz"
    if _held(p, refresh) and c.load(p)["payload"]["complete"]:
        return c.load(p)["payload"]
    bases = [f"{c.KALSHI}/series/{series}/markets/{mk['ticker']}/candlesticks",
             f"{c.KALSHI}/historical/markets/{mk['ticker']}/candlesticks"]
    a, end = candle_window(ev, mk)
    for base in (bases[::-1] if historical else bases):   # a 404 on one tier: the contract may have moved to the other
        try:
            rows, t = [], a
            while t < end:
                b = min(t + c.CANDLE_SPAN, end)
                rows += c.get(base, {"start_ts": t, "end_ts": b, "period_interval": 1}).get("candlesticks", [])
                t = b + 60
            break
        except urllib.error.HTTPError as e:
            if e.code != 404 or base == (bases[0] if historical else bases[1]):
                raise
    start = c.kalshi_start(ev, mk)
    rec = {"ticker": mk["ticker"], "from": a, "to": end, "candlesticks": rows,
           "complete": bool(start) and end >= int(start.timestamp()) + POST or mk.get("status") in ("finalized", "settled")}
    c.save(series, f"candles_{mk['ticker']}", base, rec, root=raw or RAW)
    return rec


def collect(series=SERIES, refresh=False, limit=None, raw=None):
    """Capture the series. Safe to run again: it only asks for what it does not hold. A request that is still
    refused after the back-off in collect.get (429, server errors) ends the run with what was saved. A request the
    server rejects outright (any other 4xx, which collect.get raises at once) is recorded in `errors` and in
    errors.json.gz beside the raw files, and the run goes on to the next event or contract."""
    done = {"events": 0, "contracts": 0, "fetched": 0, "stopped": None, "errors": []}
    bad = lambda what, e: done["errors"].append({"what": what, "code": e.code, "url": (e.url or "").split("?")[0]})
    try:
        evs = events(series, refresh, raw)
        done["events"] = len(evs)
        for ev in evs[:limit]:
            before = _held((raw or RAW) / series / f"event_{ev['event_ticker']}.json.gz", refresh)
            try:
                rec = event_markets(ev, series, refresh, raw)
            except urllib.error.HTTPError as e:
                bad(ev["event_ticker"], e)
                continue
            done["fetched"] += not before
            for mk in rec["markets"]:
                had = _held((raw or RAW) / series / f"candles_{mk['ticker']}.json.gz", refresh)
                try:
                    market_candles(ev, mk, rec["historical"], series, refresh, raw)
                except urllib.error.HTTPError as e:
                    bad(mk["ticker"], e)
                    continue
                done["contracts"] += 1
                done["fetched"] += not had
    except RuntimeError as e:   # rate limited past the back-off: the next run carries on from the saved files
        done["stopped"] = str(e)[:120]
    if done["errors"]:
        c.save(series, "errors", f"requests rejected while collecting {series}", done["errors"], root=raw or RAW)
    print(f"{series}: {done['events']} events listed, {done['contracts']} contracts held, {done['fetched']} files fetched"
          + (f"; {len(done['errors'])} rejected and skipped (errors.json.gz)" if done["errors"] else "")
          + (f"; stopped early ({done['stopped']}), run again to resume" if done["stopped"] else ""))
    return done


# %% what a contract settles on
def find_nations(text):
    """Test nations named in the text, in the order they appear."""
    hits = []
    for n in c.NATIONS:
        for m in re.finditer(rf"\b{re.escape(n)}\b", text or "", re.I):
            hits.append((m.start(), n))
    out = []
    for _, n in sorted(hits):
        if n not in out:
            out.append(n)
    return out


def parse(mk, ev=None):
    """What one contract settles on: sides, team, scope, innings, threshold, direction and the settled outcome
    (`over`: 1 if the total finished above the threshold, 0 if not, NaN if open or void). `note` says why a
    contract cannot be scored."""
    ev = ev or {}
    title, sub, rules = mk.get("title") or "", mk.get("yes_sub_title") or "", mk.get("rules_primary") or ""
    notes = []
    pair = find_nations(ev.get("title") or "") or find_nations(rules)
    if c.NOT_SENIOR.search(ev.get("title") or "") or len(pair) != 2:
        notes.append("not two Test nations")
    # the side: named before the threshold in the sub-title, else "scored by <team> is above" in the rules
    m = re.match(r"\s*(.+?)\s*[:,-]?\s+(?:\w+\s+innings\s+)?(?:over|under|above|below|more than|fewer than|less than)\b", sub, re.I)
    team_raw = m.group(1).strip() if m else None
    if not team_raw:
        m = re.search(r"scored by\s+(.+?)\s+(?:in (?:its|their|the)|is|are)\b", rules, re.I)
        team_raw = m.group(1).strip() if m else None
    named = find_nations(team_raw or "")
    team = named[0] if len(named) == 1 else None
    # the innings: an ordinal next to "innings" anywhere in the contract's own text
    found = {ORDINAL[x.lower()] for x in re.findall(r"\b(1st|first|2nd|second|3rd|third|4th|fourth)[\s-]+innings?\b",
                                                    " ".join([title, sub, rules]), re.I)}
    innings = found.pop() if len(found) == 1 else None
    if innings is None:
        notes.append("innings not stated" if not found else "more than one innings named")
    of_match = bool(re.search(r"innings? of the (?:match|test|game)", " ".join([title, sub, rules]), re.I))
    scope = "match" if (of_match or not team_raw) else "team"
    if scope == "team" and innings in (3, 4):
        scope = "match"   # "third innings" is a match innings whoever is named
    kind = (mk.get("strike_type") or "").lower()
    if kind in ("greater", "greater_or_equal"):
        thr, direction = mk.get("floor_strike"), "over"
        if kind == "greater_or_equal" and thr is not None:
            thr = float(thr) - 0.5   # at least N runs is the same as over N - 0.5
    elif kind in ("less", "less_or_equal"):
        thr, direction = mk.get("cap_strike"), "under"
        if kind == "less_or_equal" and thr is not None:
            thr = float(thr) + 0.5
    else:
        thr, direction = None, None
        notes.append(f"strike type {kind or 'missing'}")
    val = mk.get("settlement_value_dollars")
    val = float(val) if val not in (None, "") else np.nan
    res = (mk.get("result") or "").lower()
    over = np.nan
    if mk.get("status") in ("finalized", "settled") and direction:
        if res in ("yes", "no") and (np.isnan(val) or val in (0.0, 1.0)):
            yes = 1.0 if res == "yes" else 0.0
            over = yes if direction == "over" else 1.0 - yes
        else:
            notes.append("void or settled at a fair price")
    return dict(event_ticker=mk.get("event_ticker"), ticker=mk.get("ticker"), title=title,
                a=pair[0] if len(pair) == 2 else None, b=pair[1] if len(pair) == 2 else None, team_raw=team_raw, team=team,
                scope=scope, innings=innings, threshold=float(thr) if thr is not None else np.nan, direction=direction,
                status=mk.get("status"), result=res or None, settle_value=val, over=over,
                volume=float(mk.get("volume_fp") or mk.get("volume") or 0), note="; ".join(notes))


# %% the price of "over" at a time
def quotes(candles):
    """Frame of ts, price, spread from one-minute candles: two-sided quotes only (mid of closing bid and ask)."""
    from models.intl.market.prices import kalshi_candle
    rows = [r for r in map(kalshi_candle, candles) if r and not np.isnan(r[2])]
    return pd.DataFrame(rows, columns=["ts", "price", "spread", "volume"]).sort_values("ts").reset_index(drop=True)


def price_at(q, when, max_age=MAX_AGE, max_spread=MAX_SPREAD):
    """(yes price, spread, age in minutes) of the last two-sided quote at or before `when`; NaNs if there is none
    within `max_age` or its spread is above `max_spread`."""
    k = q[q.ts <= when]
    if not len(k):
        return np.nan, np.nan, np.nan
    r = k.iloc[-1]
    age = (when - r.ts).total_seconds() / 60
    if when - r.ts > max_age or r.spread > max_spread:
        return np.nan, float(r.spread), age
    return float(r.price), float(r.spread), age


# %% the normalised table
def table(series=SERIES, raw=None, fx=None, starts=None):
    """One row per contract (COLS). Chances are for "over the threshold" whichever way the contract is written."""
    from models.intl.market import prices as px, starts as st
    d = (raw or RAW) / series
    rows = []
    files = sorted(d.glob("event_*.json.gz")) if d.exists() else []
    if files:
        fx = px.fixtures() if fx is None else fx
        starts = st.load() if starts is None else starts
    for p in files:
        rec = c.load(p)["payload"]
        ev = rec["event"]
        for mk in rec["markets"]:
            r = dict(series=series, **parse(mk, ev))
            t0 = c.kalshi_start(ev, mk)
            r["market_start_utc"] = r["start_utc"] = pd.Timestamp(t0) if t0 else pd.NaT
            r["match_id"] = None
            if r["a"] and t0 is not None:
                k = px.key(dict(a=r["a"], b=r["b"], start=pd.Timestamp(t0)), fx)
                if k is not None:
                    r["match_id"] = str(k.match_id)
                    r["start_utc"] = st.safe(pd.Timestamp(t0), k.match_id, starts)
                else:
                    r["note"] = "; ".join(x for x in (r["note"], "no match in cricsheet or the schedule") if x)
            cp = d / f"candles_{mk['ticker']}.json.gz"
            if cp.exists() and t0 is not None:
                q = quotes(c.load(cp)["payload"]["candlesticks"])
                flip = (lambda v: 1 - v) if r["direction"] == "under" else (lambda v: v)
                p3, s3, a3 = price_at(q, r["start_utc"] - LEAD)
                pc, sc, _ = price_at(q, r["start_utc"])
                r.update(p_h3=flip(p3), spread_h3=s3, age_h3_min=a3, p_close=flip(pc), spread_close=sc)
            rows.append(r)
    return pd.DataFrame(rows, columns=COLS)


def build(series=SERIES):
    """The table of one series. Only the Test series is written to the tracked file."""
    t = table(series)
    if series == SERIES:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        t.to_csv(OUT, index=False)
    settled = t.over.notna()
    print(f"{OUT.relative_to(ROOT) if series == SERIES else series}: {len(t)} contracts in {t.event_ticker.nunique()} events; {int(settled.sum())} settled at 0 or 1, "
          f"{int((settled & t.p_h3.notna()).sum())} of them priced three hours before the start, "
          f"{t[settled].match_id.nunique()} matched Tests")
    return t


# %% the simulator's chance of a total above a threshold
_PHI = np.frompyfunc(lambda z: 0.5 * (1 + math.erf(z / math.sqrt(2))), 1, 1)


def phi(z):
    return np.asarray(_PHI(np.asarray(z, float)), float)


def probit(p):
    from statistics import NormalDist
    return np.asarray(np.frompyfunc(NormalDist().inv_cdf, 1, 1)(np.asarray(p, float)), float)


ZL = probit(LEVELS)


def p_over(threshold, q):
    """P(total > threshold) from the five stored quantiles: straight lines between them on the normal-score scale,
    the outer segments carried into the tails. `q` is n x 5 (or 5), `threshold` n (or a scalar)."""
    q = np.atleast_2d(np.asarray(q, float))
    q = q + np.arange(q.shape[1]) * 1e-6   # tied quantiles: keep them increasing
    t = np.broadcast_to(np.asarray(threshold, float), (len(q),))
    j = np.clip((q < t[:, None]).sum(1) - 1, 0, q.shape[1] - 2)   # the segment each threshold falls in or beyond
    i = np.arange(len(q))
    z = ZL[j] + (t - q[i, j]) * (ZL[j + 1] - ZL[j]) / (q[i, j + 1] - q[i, j])
    return 1.0 - phi(z)


def walkforward(base=None):
    """Long table of the walk-forward first-innings forecasts: match_id, team, side, q05..q95, mean, sd, actual."""
    rows = []
    for f in sorted((base or BACKTEST).glob("*/sim_lofo16.parquet")):
        d = pd.read_parquet(f)
        for s in ("A", "B"):
            g = pd.DataFrame({"match_id": d.match_id.astype(str), "date": d.date, "fold": d.fold, "team": d[s], "side": s,
                              "mean": d[f"x_t1{s}"], "sd": d[f"sd_t1{s}"], "actual": d[f"t1{s}"]})
            for lv in LEVELS:
                g[f"q{round(lv * 100):02d}"] = d[f"q{round(lv * 100):02d}_t1{s}"].to_numpy(float)
            rows.append(g)
    return pd.concat(rows, ignore_index=True).assign(source="walkforward") if rows else pd.DataFrame()


def published(sheets=None, lead=LEAD):
    """The same from the Schedule sheets in git history: the last one built at or before the time the price is
    read (`lead` before each Test's start), with the match still to begin and no toss recorded. So the forecast
    knows what the market could know at that hour and no more. `xi` says where each side's line-up came from
    (announced or guessed). `sheets` is [sheet] oldest first (default: the saved ones; run
    `python -m models.intl.market.ledger fetch` first)."""
    if sheets is None:
        sheets = [c.load(f)["payload"] for f in sorted(SHEETS.glob("schedule_*.json.gz"))] if SHEETS.exists() else []
    best = {}
    for sheet in sheets:
        built = pd.Timestamp(sheet["generated_utc"])
        for fx in sheet.get("fixtures", []):
            pr = fx.get("proj")
            if (not pr or fx.get("status") != "pre" or not fx.get("start_utc") or fx.get("toss")
                    or built > pd.Timestamp(fx["start_utc"]) - lead):
                continue
            for s in ("A", "B"):
                t = pr.get(s) or {}
                if len(t.get("t1_q") or []) != len(LEVELS) or (best.get((fx["id"], s), {}).get("built", built) > built):
                    continue
                best[(fx["id"], s)] = dict(match_id=str(fx["id"]), date=pd.Timestamp(fx["date"]), fold="published", team=fx[s],
                                           side=s, mean=t.get("t1_mean"), sd=np.nan, actual=np.nan, built=built,
                                           xi=((fx.get("lineups") or {}).get(s) or {}).get("source"),
                                           **{f"q{round(lv * 100):02d}": float(v) for lv, v in zip(LEVELS, t["t1_q"])})
    return pd.DataFrame(list(best.values())).assign(source="published") if best else pd.DataFrame()


def forecasts(prefer="published", w=None, p=None):
    """One forecast per Test and side, with its `source`.

    prefer="published" (the declared comparison with the market): the projection published before the price time
    where there is one, else the walk-forward row. The walk-forward simulation is built from the XI that played,
    the batting order used and the overs each bowler bowled in that match, none of which the market knows three
    hours before the start; a contract scored from it is counted apart (score: `by_source`).
    prefer="walkforward": the walk-forward row where there is one. A secondary reading, labelled as such."""
    w = walkforward() if w is None else w
    p = published() if p is None else p
    first, second = (p, w) if prefer == "published" else (w, p)
    if len(first) and len(second):
        second = second[~second.match_id.isin(first.match_id)]
    return pd.concat([x for x in (first, second) if len(x)], ignore_index=True) if len(w) or len(p) else pd.DataFrame()


QCOLS = [f"q{round(lv * 100):02d}" for lv in LEVELS]


def sim_chance(t, fc):
    """The simulator's P(over) for each contract row, with `approx` true where it is the even mixture of the two
    sides (a contract on the first innings of the match). NaN where the contract cannot be priced: innings other
    than a first innings, or no forecast."""
    by = {(r.match_id, r.team): r for r in fc.itertuples()} if len(fc) else {}
    p, approx = [], []
    for r in t.itertuples():
        one = lambda team: (float(p_over(r.threshold, [getattr(by[(r.match_id, team)], k) for k in QCOLS])[0])
                            if (r.match_id, team) in by else np.nan)
        if r.innings != 1 or not r.match_id or np.isnan(r.threshold):
            p.append(np.nan), approx.append(False)
        elif r.scope == "team":
            p.append(one(r.team)), approx.append(False)
        else:
            p.append(0.5 * (one(r.a) + one(r.b))), approx.append(True)
    return np.array(p, float), np.array(approx, bool)


# %% scores and intervals
def brier(p, y):
    return (np.asarray(p, float) - np.asarray(y, float)) ** 2


def logloss(p, y, clip=CLIP):
    p, y = np.clip(np.asarray(p, float), clip, 1 - clip), np.asarray(y, float)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def cluster_boot(x, groups, stat=np.mean, n=4000, seed=20261221):
    """stat(x) with a 95% interval from resampling whole groups (Tests). x may be 2-D (rows are observations)."""
    x = np.asarray(x, float)
    ids, inv = np.unique(np.asarray(groups), return_inverse=True)
    members = [np.flatnonzero(inv == g) for g in range(len(ids))]
    rng = np.random.default_rng(seed)
    bs = [stat(x[np.concatenate([members[g] for g in rng.integers(0, len(ids), len(ids))])]) for _ in range(n)]
    lo, hi = np.nanpercentile(bs, [2.5, 97.5])
    return dict(value=float(stat(x)), lo=float(lo), hi=float(hi), groups=int(len(ids)), n=int(len(x)))


def ladder_normal(thresholds, p):
    """(mean, sd) of the normal whose chances of exceeding the thresholds best fit `p` (least squares on the
    normal-score scale). None unless there are two different thresholds and the chances fall with the threshold."""
    t, p = np.asarray(thresholds, float), np.clip(np.asarray(p, float), 1e-4, 1 - 1e-4)
    if len(np.unique(t)) < 2:
        return None
    b, a = np.polyfit(t, probit(1 - p), 1)   # z = (t - mu) / sd
    return (float(-a / b), float(1 / b)) if b > 0 else None


def score(t=None, fc=None, n=4000, fc_walkforward=None):
    """Test M of the declaration: the simulator against the market on settled, priced first-innings contracts.
    The verdict rests on `fc` (default: the published pre-start projection where one exists). `by_source` counts
    the scored contracts by where their forecast came from; `published_only` repeats the Brier difference on the
    contracts with a published forecast; `walkforward_secondary` repeats it with the walk-forward forecasts
    (default: forecasts("walkforward") when `fc` is not given), which know the XI, order and bowling shares."""
    t = table() if t is None else t
    out = dict(contracts=int(len(t)), settled=int(t.over.notna().sum()) if len(t) else 0, scored=0, tests=0, verdict="no markets")
    if not len(t):
        return out
    if fc is None:
        fc, fc_walkforward = forecasts("published"), forecasts("walkforward") if fc_walkforward is None else fc_walkforward
    t = t.copy()
    by = {(r.match_id, r.team): getattr(r, "source", None) for r in fc.itertuples()} if len(fc) else {}
    src = lambda r, team: by.get((r.match_id, team)) or "unknown"
    t["source"] = [src(r, r.team) if r.scope == "team" else "/".join(sorted({src(r, r.a), src(r, r.b)})) for r in t.itertuples()]
    t["p_sim"], t["approx"] = sim_chance(t, fc)
    k = t[t.over.notna() & t.p_h3.notna() & t.p_sim.notna()]
    out.update(scored=int(len(k)), tests=int(k.match_id.nunique()), approximate=int(k.approx.sum()))
    if not len(k):
        out["verdict"] = "no contract is settled, priced and forecast"
        return out
    out["by_source"] = {str(a): int(b) for a, b in k.source.value_counts().items()}
    for name, f in (("brier", brier), ("logloss", logloss)):
        s, m = f(k.p_sim, k.over), f(k.p_h3, k.over)
        out[name] = dict(simulator=float(s.mean()), market=float(m.mean()), diff=cluster_boot(s - m, k.match_id, n=n))
    pub = k[k.source == "published"]
    if len(pub) and len(pub) < len(k):
        out["published_only"] = dict(scored=int(len(pub)), tests=int(pub.match_id.nunique()),
                                     brier_diff=cluster_boot(brier(pub.p_sim, pub.over) - brier(pub.p_h3, pub.over), pub.match_id, n=n))
    if fc_walkforward is not None and len(fc_walkforward):
        pw = sim_chance(t, fc_walkforward)[0]
        kw = t[t.over.notna() & t.p_h3.notna() & ~np.isnan(pw)].assign(p_w=pw[t.over.notna() & t.p_h3.notna() & ~np.isnan(pw)])
        if len(kw):
            out["walkforward_secondary"] = dict(
                scored=int(len(kw)), tests=int(kw.match_id.nunique()), note="knows the XI, batting order and bowling shares of the match",
                brier_diff=cluster_boot(brier(kw.p_w, kw.over) - brier(kw.p_h3, kw.over), kw.match_id, n=n))
    ratios = []
    for (mid, team), g in k[k.scope == "team"].groupby(["match_id", "team"]):
        a, b = ladder_normal(g.threshold, g.p_sim), ladder_normal(g.threshold, g.p_h3)
        if a and b:
            ratios.append((mid, math.log(a[1] / b[1])))
    if ratios:
        r = pd.DataFrame(ratios, columns=["match_id", "log_sd_ratio"])
        out["log_sd_ratio"] = cluster_boot(r.log_sd_ratio, r.match_id, stat=np.median, n=n)
    if out["tests"] < MIN_TESTS:
        out["verdict"] = f"a record, not a test: {out['tests']} Tests, {MIN_TESTS} needed"
    else:
        d, w = out["brier"]["diff"], out.get("log_sd_ratio")
        out["verdict"] = ("simulator worse than market" if d["lo"] > 0 else "simulator better than market" if d["hi"] < 0
                          else "interval includes zero") + (
            "" if not w else "; simulator wider" if w["lo"] > 0 else "; simulator narrower" if w["hi"] < 0 else "; width: interval includes zero")
    return out


# %% entry point
if __name__ == "__main__":
    args = [a for a in sys.argv[2:] if not a.startswith("--")]
    opt = dict(a[2:].split("=", 1) for a in sys.argv[2:] if a.startswith("--") and "=" in a)
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "collect":
        collect(opt.get("series", SERIES), refresh="--refresh" in sys.argv, limit=int(opt["limit"]) if "limit" in opt else None)
    elif cmd == "build":
        build(opt.get("series", SERIES))
    elif cmd == "score":
        print(score())
    else:
        sys.exit(__doc__)
