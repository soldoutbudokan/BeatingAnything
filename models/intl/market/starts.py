"""Scheduled first-ball times (UTC) of men's Tests and ODIs, from ESPN's cricket score panel.

A market's own start time is not always right. Kalshi's older ODI events carry only a date, and the start inferred
from the expected expiration was seven hours late for Bangladesh v New Zealand on 17 April 2026: the price "ten
minutes before the start" would have been one from the second innings. ESPN's event ids are the ids Cricsheet uses,
so one request per match date gives a start for every match, independent of any market.

The scheduled time is used, not the actual one: a delayed toss only makes the price older, never in-play. The price
tables read each state against the earlier of this start and the market's own (`safe`).

ESPN marks a day-night match "(D/N)" in its description; the table keeps the mark (`night`), which the ball model reads.

Raw panels are saved verbatim with their fetch time under data/raw/markets/starts/ (ignored); the table
data/markets/starts.csv is tracked.

Usage: python -m models.intl.market.starts fetch [--since 2024-08-01] | table | check
"""
# %% imports
import sys
import time
from datetime import timedelta

import pandas as pd

from models.intl.market import collect as c
from models.intl.market.collect import NATIONS, ROOT
from models.intl.schedule import API, CLASS, NIGHT_MARK, get

RAW = ROOT / "data" / "raw" / "markets" / "starts"
OUT = ROOT / "data" / "markets" / "starts.csv"
MATCHES = {f: ROOT / "data" / "processed" / "intl" / f / "matches.parquet" for f in ("test", "odi")}
SINCE = "2024-08-01"      # the first cricket market in any capture is an August 2024 ODI
COLS = ["match_id", "fmt", "start_utc", "name", "league", "league_id", "panel_date", "night"]


# %% which matches
def wanted(since=SINCE):
    """Cricsheet Tests and ODIs between the model's nations from `since` on: match_id, fmt, date."""
    out = []
    for fmt, path in MATCHES.items():
        if not path.exists():
            continue
        d = pd.read_parquet(path, columns=["match_id", "date", "team1", "team2"])
        d["date"] = pd.to_datetime(d["date"])
        d = d[(d["date"] >= pd.Timestamp(since)) & d.team1.isin(NATIONS) & d.team2.isin(NATIONS)]
        out.append(d.assign(fmt=fmt, match_id=d.match_id.astype(str))[["match_id", "fmt", "date"]])
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=["match_id", "fmt", "date"])


# %% fetch
def panel_file(day):
    return RAW / "espn" / f"scorepanel_{day:%Y%m%d}.json.gz"


def panel(day, refresh=False):
    """One day's score panel, from disk if saved."""
    f = panel_file(day)
    if f.exists() and not refresh:
        return c.load(f)["payload"]
    url = f"{API}/scorepanel?dates={day:%Y%m%d}"
    payload = get(url)
    c.save("espn", f"scorepanel_{day:%Y%m%d}", url, payload, root=RAW)
    time.sleep(0.25)
    return payload


def events(payload):
    """(match_id, fmt, start_utc, name, league, league_id, night) for each men's Test or ODI in a score panel (every
    series of a day) or in one series' scoreboard. night: marked "(D/N)" by ESPN."""
    groups = payload.get("scores") or [payload]
    for s in groups:
        lg = (s.get("leagues") or [{}])[0]
        for ev in s.get("events", []):
            fmt = CLASS.get((((ev.get("competitions") or [{}])[0]).get("class") or {}).get("internationalClassId"))
            if fmt and ev.get("date") and ev.get("id"):
                yield (str(ev["id"]), fmt, ev["date"], ev.get("name") or "", lg.get("name") or "", str(lg.get("id") or ""),
                       NIGHT_MARK in (ev.get("description") or ""))


def scoreboard(league, day):
    """One series' scoreboard for a day, from disk if saved."""
    f = RAW / "espn" / f"scoreboard_{league}_{day:%Y%m%d}.json.gz"
    if f.exists():
        return c.load(f)["payload"]
    url = f"{API}/{league}/scoreboard?dates={day:%Y%m%d}"
    payload = get(url)
    c.save("espn", f.name[:-len(".json.gz")], url, payload, root=RAW)
    time.sleep(0.25)
    return payload


def fetch(since=SINCE, refresh=False):
    """Save the panel of every wanted match date, newest first; a match missing from its own date's panel is looked
    for on the days either side (a panel is cut on ESPN's clock, not the ground's). A panel does not list every
    series, so a match still missing is looked for on the scoreboard of each series seen within three weeks of it.
    ESPN answers 504 for a date in bursts: a failed request is skipped and a later run fills it in (saved
    responses are not fetched again)."""
    w = wanted(since)
    found, failed = set(), []
    for day in sorted(w["date"].unique(), reverse=True):
        try:
            found |= {e[0] for e in events(panel(pd.Timestamp(day), refresh))}
        except RuntimeError as e:
            failed.append(str(e))
    for r in w[~w.match_id.isin(found)].itertuples():
        for off in (-1, 1):
            try:
                found |= {e[0] for e in events(panel(r.date + timedelta(days=off), refresh))}
            except RuntimeError as e:
                failed.append(str(e))
            if r.match_id in found:
                break
    seen = table(quiet=True)
    seen["day"] = pd.to_datetime(seen.start_utc, utc=True).dt.tz_localize(None)
    for r in w[~w.match_id.isin(found)].itertuples():
        near = seen[(seen.fmt == r.fmt) & ((seen.day - r.date).abs() <= timedelta(days=21)) & (seen.league_id != "")]
        for lg in near.league_id.unique():
            for off in (0, -1):
                try:
                    found |= {e[0] for e in events(scoreboard(lg, r.date + timedelta(days=off)))}
                except RuntimeError as e:
                    failed.append(str(e))
                if r.match_id in found:
                    break
            if r.match_id in found:
                break
    missing = w[~w.match_id.isin(found)]
    print(f"starts: {len(w)} matches wanted, {len(w) - len(missing)} found, {len(failed)} requests failed")
    for r in missing.itertuples():
        print(f"  no start for {r.fmt} {r.match_id} on {r.date:%Y-%m-%d}")
    for e in failed[:10]:
        print("  warn:", e)
    return missing


# %% table
def table(quiet=False):
    """One row per match seen in the saved responses. A match shown on several days (every day of a Test) keeps the
    row from the earliest; all give the same start."""
    rows = []
    for f in sorted((RAW / "espn").glob("score*.json.gz")):
        day = f.name[:-len(".json.gz")].split("_")[-1]
        for mid, fmt, start, name, league, lid, night in events(c.load(f)["payload"]):
            rows.append(dict(match_id=mid, fmt=fmt, start_utc=start, name=name, league=league, league_id=lid, panel_date=day,
                             night=int(night)))
    d = pd.DataFrame(rows, columns=COLS)
    clash = d.groupby("match_id").start_utc.nunique()
    if (clash > 1).any() and not quiet:
        print("warn: responses disagree on the start of", list(clash[clash > 1].index))
    return d.sort_values(["panel_date", "match_id"]).drop_duplicates("match_id").reset_index(drop=True)


def write():
    d = table()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT, index=False)
    print(f"{OUT.name}: {len(d)} matches ({(d.fmt == 'test').sum()} Tests, {(d.fmt == 'odi').sum()} ODIs)")
    return d


def load():
    """match_id -> scheduled start (UTC timestamp); empty if the table has not been built."""
    if not OUT.exists():
        return {}
    d = pd.read_csv(OUT, dtype={"match_id": str})
    return dict(zip(d.match_id, pd.to_datetime(d.start_utc, utc=True)))


def safe(market_start, match_id, starts):
    """The time to treat as the first ball: the earlier of the market's own start and ESPN's scheduled one, so a
    price is never read after either. Sources disagree by half an hour often enough (a start listed at the toss)
    that neither is taken as right alone."""
    e = starts.get(str(match_id))
    if e is None:
        return market_start
    own = market_start if market_start.tzinfo else market_start.tz_localize("UTC")
    return market_start if own <= e else (e if market_start.tzinfo else e.tz_localize(None))


# %% check the price tables against it
def check(tol_min=30):
    """Each priced market's own start against ESPN's, for the Test and ODI tables. Lists those more than `tol_min`
    apart; returns them."""
    s = load()
    out = []
    for fmt in ("test", "odi"):
        f = ROOT / "data" / "markets" / fmt / "prices.csv.gz"
        if not f.exists():
            continue
        p = pd.read_csv(f, dtype={"match_id": str})
        if "market_start" in p.columns:      # a table already re-based on ESPN keeps the market's own time here
            p["start"] = p["market_start"]
        p["start"] = pd.to_datetime(p["start"], utc=True, format="ISO8601")
        m = p.drop_duplicates(["match_id", "source", "market_id"])[["match_id", "source", "market_id", "team1", "team2", "start"]]
        m = m.assign(fmt=fmt, espn=m.match_id.map(s))
        m["diff_min"] = (m["start"] - m["espn"]).dt.total_seconds() / 60
        known = m[m.espn.notna()]
        bad = known[known.diff_min.abs() > tol_min]
        print(f"{fmt}: {len(m)} markets on {m.match_id.nunique()} matches; ESPN start known for {known.match_id.nunique()}; "
              f"{len(bad)} markets on {bad.match_id.nunique()} matches more than {tol_min} min apart")
        out.append(bad)
    bad = pd.concat(out, ignore_index=True) if out else pd.DataFrame()
    if len(bad):
        print(bad.sort_values(["fmt", "match_id", "source"]).to_string(index=False))
    return bad


# %% entry point
if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "fetch":
        since = sys.argv[sys.argv.index("--since") + 1] if "--since" in sys.argv else SINCE
        fetch(since, refresh="--refresh" in sys.argv)
        write()
    elif cmd == "table":
        write()
    elif cmd == "check":
        check()
    else:
        sys.exit(__doc__)
