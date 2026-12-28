"""What a man has done outside the format being modelled: first-class, List A, T20 and the other international format.

    python -m models.intl.records          # Cricsheet's archive of every men's match -> data/processed/intl/records.parquet

Each man's runs and dismissals in a match are set against what the same match gave an average player: the match's own rates in
each phase, times what men in his batting slot usually make (measured on matches before 2015). Pitch, era and competition cancel.
His record before a date is the log ratio of the two sums over the matches that had ended by then, pulled towards level by some
balls of ordinary play. A batter's scoring rate fades, half of it in two years; dismissals and bowling do not. Both choices are the
ones that explained most of what the ball model missed in 2015 to 2018. The fit (block "dom") learns what a record is worth in
Tests and in ODIs.

Cricsheet has ball-by-ball T20s from 2005, County Championship, Plunket Shield, Sheffield Shield, English and Australian one-day
cups and Sri Lankan domestic cricket from about 2014, and nothing of India's or Pakistan's first-class cricket.
"""
# %% imports
import json
import sys
import time
import zipfile
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl.config import FORMATS, ROOT

ZIP = ROOT / "data" / "raw" / "cricsheet" / "all_male_json.zip"
NAME = "records.parquet"
FAMILY = {"Test": "TEST", "ODI": "ODI", "MDM": "FC", "ODM": "LA", "T20": "T20", "IT20": "T20"}
SOURCES = {"test": ("FC", "LA", "T20", "ODI"), "odi": ("FC", "LA", "T20", "TEST")}
PULL = {"FC": 300.0, "TEST": 300.0, "LA": 150.0, "ODI": 150.0, "T20": 150.0}   # balls of ordinary play every record starts from
FADE = 2.0                               # years in which a batter's scoring record loses half its weight
LEVELS = [1, 300, 1500]                  # balls behind a record: none, under 300, under 1,500, more
SLOTS_BEFORE = pd.Timestamp("2015-01-01")
BOWLERS = {"bowled", "caught", "lbw", "stumped", "caught and bowled", "hit wicket"}
NOT_OUT = {"retired hurt", "retired not out"}
SUMS = ["n", "r", "o", "xr", "xo"]
PREFIX = {"bat": "b", "bowl": "w"}       # the frame's record columns: b_FC_n, b_FC_a, b_FC_o, ... and w_FC_n, ...
_ZIP = None


# %% one match
def phase(family, over):
    """Powerplay, middle or death of a limited-overs innings; long matches have one phase."""
    if family == "T20":
        return 0 if over < 6 else 1 if over < 15 else 2
    if family in ("LA", "ODI"):
        return 0 if over < 10 else 1 if over < 40 else 2
    return 0


def match_records(d, family):
    """Balls, runs and dismissals of every man who batted (side "bat") or bowled ("bowl") in a match, with xr and xo: what those
    balls would have brought at the match's own rates, phase by phase; and `place`, where he went in in his side's first innings (nothing if he did not)."""
    bat, bowl, went = [], [], {}
    for inn, innings in enumerate(d["innings"]):
        if innings.get("super_over"):
            continue
        order = {}
        went.setdefault(innings.get("team"), order)
        for ov in innings.get("overs", []):
            ph = phase(family, ov["over"])
            for x in ov["deliveries"]:
                e = x.get("extras", {})
                wide, noball = "wides" in e, "noballs" in e
                for w in (x["batter"], x["non_striker"]):
                    order.setdefault(w, min(len(order) + 1, 11))
                falls = x.get("wickets", [])
                if not wide:
                    out = sum(w["player_out"] == x["batter"] and w["kind"] not in NOT_OUT for w in falls)
                    bat.append((x["batter"], order[x["batter"]], ph, 1, x["runs"]["batter"], out))
                bowl.append((x["bowler"], np.nan, ph, int(not (wide or noball)),
                             x["runs"]["total"] - e.get("byes", 0) - e.get("legbyes", 0), sum(w["kind"] in BOWLERS for w in falls)))
    out = []
    for side, rows in (("bat", bat), ("bowl", bowl)):
        q = pd.DataFrame(rows, columns=["p", "pos", "ph", "n", "r", "o"])
        if not q["n"].sum():
            continue
        t = q.groupby("ph")[["n", "r", "o"]].sum()
        rate = t[["r", "o"]].div(t["n"].clip(lower=1), axis=0)
        q["xr"], q["xo"] = q["n"] * q["ph"].map(rate["r"]), q["n"] * q["ph"].map(rate["o"])
        g = q.groupby("p")
        r = g[SUMS].sum().assign(pos=g["pos"].mean(), side=side).reset_index()
        out.append(r.assign(place=r["p"].map({p: k for o in went.values() for p, k in o.items()})))
    return pd.concat(out, ignore_index=True) if out else None


def _open():
    global _ZIP
    _ZIP = zipfile.ZipFile(ZIP)


def _one(name):
    d = json.loads(_ZIP.read(name))
    h = d["info"]
    if "innings" not in d or h["match_type"] not in FAMILY:
        return None
    r = match_records(d, FAMILY[h["match_type"]])
    if r is None:
        return None
    r["p"] = r["p"].map(h["registry"]["people"])
    return r.assign(family=FAMILY[h["match_type"]], match_id=name[:-5], date=h["dates"][0], last=h["dates"][-1])


def build(path=None, procs=4):
    """Every man's record in every match of the archive, slot norms applied."""
    path = path or FORMATS["test"].proc.parent / NAME
    _open()
    names = [n for n in _ZIP.namelist() if n.endswith(".json")]
    with Pool(procs, initializer=_open) as pool:
        r = pd.concat([x for x in pool.imap_unordered(_one, names, chunksize=50) if x is not None], ignore_index=True)
    r["date"], r["last"] = pd.to_datetime(r["date"]), pd.to_datetime(r["last"])
    r = at_slot(r.dropna(subset=["p"])).sort_values(["last", "match_id", "side", "p"], ignore_index=True)
    r[[*SUMS, "place"]] = r[[*SUMS, "place"]].astype("float32")
    r.astype({"family": "category", "side": "category"}).drop(columns="pos").to_parquet(path, index=False)
    print(f"records: {len(r):,} rows of {r['p'].nunique():,} men in {r['match_id'].nunique():,} matches to {r['last'].max().date()}")


def at_slot(r):
    """Multiply a batter's expected runs and dismissals by what his slot makes of the match average, measured before 2015."""
    e = r[(r["side"] == "bat") & (r["last"] < SLOTS_BEFORE)]
    t = e.groupby(["family", e["pos"].round()])[["r", "xr", "o", "xo"]].sum()
    norm = pd.DataFrame({"xr": t["r"] / t["xr"], "xo": t["o"] / t["xo"]})
    at = pd.MultiIndex.from_arrays([r["family"], r["pos"].round()])
    r = r.copy()
    for c in ("xr", "xo"):
        r[c] = r[c] * np.where(r["side"] == "bat", norm[c].reindex(at).fillna(1.0).to_numpy(), 1.0)
    return r


# %% a man's record at a date
def rates(r):
    """Runs and dismissals a ball of each side and family: what an ordinary ball adds to a record. From matches before 2015."""
    t = r[r["last"] < SLOTS_BEFORE].groupby(["side", "family"], observed=True)[["n", "r", "o"]].sum()
    return {k: (v["r"] / v["n"], v["o"] / v["n"]) for k, v in t.iterrows()}


def stated(t, family, rate):
    """(level, runs, dismissals) of sums t: how many balls stand behind the record, and its two log ratios."""
    k = PULL[family]
    mr, mo = rate
    a = np.log((t["r"] + k * mr) / (t["xr"] + k * mr))
    o = np.log((t["o"] + k * mo) / (t["xo"] + k * mo))
    return (np.searchsorted(LEVELS, t["n"].to_numpy(), side="right").astype(np.int8), a.to_numpy(np.float32), o.to_numpy(np.float32))


def years(d):
    return (pd.to_datetime(d) - SLOTS_BEFORE).dt.days / 365.25


def before(r, key, side, players, dates):
    """Record columns for each (player, date): matches that ended before the date only."""
    q = pd.DataFrame({"p": np.asarray(players, object).astype(str), "date": pd.to_datetime(np.asarray(dates))})
    u = q.drop_duplicates().sort_values("date", kind="stable")
    at = pd.MultiIndex.from_frame(q)
    rate, out = rates(r), {}
    for g in SOURCES[key]:
        d = r[(r["side"] == side) & (r["family"] == g)]
        t = d.astype({c: "float64" for c in SUMS}).groupby(["p", "last"])[SUMS].sum().reset_index().sort_values("last", kind="stable")
        if side == "bat":   # weights that grow towards the present, taken off again at the date asked about
            t[["r", "xr"]] = t[["r", "xr"]].mul(2.0 ** (years(t["last"]) / FADE), axis=0)
        t[SUMS] = t.groupby("p")[SUMS].cumsum()
        m = pd.merge_asof(u, t, left_on="date", right_on="last", by="p", allow_exact_matches=False)
        m[SUMS] = m[SUMS].fillna(0.0)
        if side == "bat":
            m[["r", "xr"]] = m[["r", "xr"]].mul(2.0 ** (-years(m["date"]) / FADE), axis=0)
        m = m.set_index(["p", "date"])
        vals = pd.DataFrame(dict(zip("nao", stated(m, g, rate[(side, g)]))), index=m.index).reindex(at)
        for c in "nao":
            out[f"{PREFIX[side]}_{g}_{c}"] = vals[c].to_numpy()
    return out


def as_of(r):
    """The day after the last match on record."""
    return r["last"].max() + pd.Timedelta(days=1)


def frozen(d, r, key, date=None):
    """Deliveries with every man's record as it stood at one date (default: now), the same on all he played: what a fit or a forecast
    made that day could know of him."""
    date = as_of(r) if date is None else pd.Timestamp(date)
    for side, who in (("bat", "batter"), ("bowl", "bowler")):
        d = d.assign(**before(r, key, side, d[who], [date] * len(d)))
    return d


def dated(d, r, key):
    """Deliveries with every man's record as it stood before the match (the laboratory's first variants)."""
    for side, who in (("bat", "batter"), ("bowl", "bowler")):
        d = d.assign(**before(r, key, side, d[who], d["date"]))
    return d


def load(proc):
    """The records kept beside a format's data, or None."""
    for p in (Path(proc) / NAME, Path(proc).parent / NAME):
        if p.exists():
            return pd.read_parquet(p).astype({"family": str, "side": str})
    return None


if __name__ == "__main__":
    t0 = time.time()
    build(*(Path(a) for a in sys.argv[1:2]))
    print(f"{time.time() - t0:.0f}s")
