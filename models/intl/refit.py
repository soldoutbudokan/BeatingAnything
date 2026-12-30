"""The published ratings, fitted again on the matches that have come in: once a week by .github/workflows/cricket-refit.yml, or by hand.

    python -m models.intl.refit [odi] [test] [--check] [--force] [--skip-download]

A format is fitted again if Cricsheet has matches that its published build has not read. The new build replaces the old one only if it lies as
close to it as a few weeks of cricket explain (`faults`, with the limits in LIMIT); if not, the old files are put back, the reasons are
printed and the run fails. --check only says which formats are due. --force goes without the limits, which a change of design needs.
"""
# %% imports
import json
import os
import sys
import traceback
import urllib.error

import numpy as np
import pandas as pd

from models.intl.config import FORMATS

DOCS = ("meta", "players", "teams", "venues", "schedule")
RATES = {"bat": ("avg", "sr"), "bowl": ("avg", "econ")}
# The ODI builds of 2 November and 19 December 2026 were seven weeks and 59 new men apart. The figures in brackets are the widest between them.
LIMIT = {"alike": 0.95,       # correlation of a rating over the men both builds have (0.976)
         "level": 0.04,       # how far a rating moves on average over them, as a share (0.010)
         "side": 0.15,        # a side's chance against the full members (0.088)
         "total": 0.15,       # a side's usual first-innings total, made or conceded, as a share (0.117)
         "price": 0.15,       # a fixture's chance, both elevens being the same (0.143 between two Test builds, of which half was a new blend)
         "gone": 0.10}        # share of the men, or of the grounds, that the new build has lost


# %% what is due
def read(key):
    """The published files of a format."""
    return {n: json.loads((FORMATS[key].export / f"{n}.json").read_text()) for n in DOCS}


def due(old, m):
    """Does the match table m hold matches the published build has not read?"""
    return str(pd.Timestamp(m["date"].max()).date()) > old["meta"]["data_cutoff"] or len(m) > old["meta"]["counts"]["matches"]


# %% is the new build a small step from the old one?
def faults(old, new):
    """What speaks against publishing the new build: a list of sentences, empty if nothing does."""
    out = []
    if new["meta"]["data_cutoff"] < old["meta"]["data_cutoff"]:
        out.append(f"the data end on {new['meta']['data_cutoff']}, before the old build's {old['meta']['data_cutoff']}")
    for doc, what, name in (("players", "men", "id"), ("venues", "grounds", "venue")):
        a, b = ({x[name] for x in d[doc][doc]} for d in (old, new))
        if len(a - b) > LIMIT["gone"] * len(a):
            out.append(f"{len(a - b)} of {len(a)} {what} are gone")
    P, Q = ({p["id"]: p for p in d["players"]["players"]} for d in (old, new))
    both = sorted(set(P) & set(Q))
    for side, rates in RATES.items():
        for r in rates:
            v = np.array([[((d[i].get(side) or {}).get("all") or {}).get(r) or np.nan for d in (P, Q)] for i in both], float).reshape(-1, 2)
            v = np.log(v[np.isfinite(v).all(1)])
            if len(v) < 30:
                out.append(f"only {len(v)} men have {side} {r} in both builds")
                continue
            alike, level = np.corrcoef(v.T)[0, 1], (v[:, 1] - v[:, 0]).mean()
            if not alike >= LIMIT["alike"]:
                out.append(f"{side} {r}: a correlation of {alike:.3f} with the old ratings")
            if abs(level) > LIMIT["level"]:
                out.append(f"{side} {r}: {100 * level:+.1f}% on average")
    T, U = ({t["name"]: t["rating"] for t in d["teams"]["teams"] if t.get("rating")} for d in (old, new))
    lost = sorted(set(T) - set(U))
    if len(lost) > 2:        # a side drops out when its last match gets too old
        out.append(f"{len(lost)} sides are gone: {', '.join(lost)}")
    for t in sorted(set(T) & set(U)):
        if abs(U[t]["win_pct_fm"] - T[t]["win_pct_fm"]) > LIMIT["side"]:
            out.append(f"{t}: chance against the full members {T[t]['win_pct_fm']:.2f} to {U[t]['win_pct_fm']:.2f}")
        for k in ("bat_first_total", "bowl_first_total"):
            if abs(np.log(U[t][k] / T[t][k])) > LIMIT["total"]:
                out.append(f"{t}: {k} {T[t][k]:.0f} to {U[t][k]:.0f}")
    S, V = ({f["id"]: f for f in d["schedule"]["fixtures"] if f.get("proj")} for d in (old, new))
    for i in sorted(set(S) & set(V)):
        same = all(S[i]["lineups"][s]["order"] == V[i]["lineups"][s]["order"] for s in "AB")
        a, b = S[i]["proj"]["p_A"], V[i]["proj"]["p_A"]
        if same and abs(a - b) > LIMIT["price"]:
            out.append(f"{S[i]['A']} v {S[i]['B']} on {S[i]['date']}: {a:.2f} to {b:.2f} with the same elevens")
    if S and not V:
        out.append("no fixture has a price")
    return out


# %% the run
def facts():
    """Birth dates, hands and bowling styles of the men who have come in, if ESPN answers. True if there is anything new."""
    from models.intl import players_espn
    was = players_espn.OUT.read_bytes() if players_espn.OUT.exists() else b""
    try:
        players_espn.main()
    except (urllib.error.URLError, TimeoutError) as e:
        print(f"no player facts from ESPN this time ({e})")
    return players_espn.OUT.exists() and players_espn.OUT.read_bytes() != was


def refit(key, force=False):
    """Build a format again and keep the new files only if nothing speaks against them. Returns the faults."""
    from models.intl import meta, method, run_all, schedule
    fmt = FORMATS[key]
    old, files = read(key), {p: p.read_bytes() for p in sorted(fmt.export.iterdir()) if p.is_file()}
    try:
        run_all.build(key)
        try:
            schedule.main([key])
        except SystemExit as e:          # no fixtures fetched: the last ones stay
            print(f"{key}: {e}")
        method.main(key)
        meta.main(key)
        bad = faults(old, read(key))
    except BaseException:
        put_back(files, fmt.export)
        raise
    if bad and not force:
        put_back(files, fmt.export)
    print(f"{key}: data to {old['meta']['data_cutoff']} -> {json.loads((fmt.export / 'meta.json').read_text())['data_cutoff']};", "; ".join(bad) or "no faults")
    return bad


def put_back(files, folder):
    for p in folder.iterdir():
        if p.is_file() and p not in files:
            p.unlink()
    for p, b in files.items():
        p.write_bytes(b)
        os.utime(p, (0, 0))          # older than any fit, so that the next build makes them again and does not take them for its own


def main(argv):
    from models.intl import prep, run_all
    keys, args = [a for a in argv if a in FORMATS] or ["odi", "test"], set(argv)
    run_all.data(download="--skip-download" not in args)
    todo = [k for k in keys if "--force" in args or due(read(k), pd.read_parquet(FORMATS[k].proc / "matches.parquet", columns=["date"]))]
    print("due:", ", ".join(todo) or "nothing, the published builds have read every match")
    if "--check" in args or not todo:
        return
    if facts():
        for k in ("odi", "test"):
            prep.build(k)
    bad = {k: refit(k, "--force" in args) for k in todo}
    if any(bad.values()) and "--force" not in args:
        raise SystemExit("not published: " + "; ".join(f"{k}: {x}" for k, v in bad.items() for x in v))


def leave(run, *args):
    """Run it and end the process there and then with its exit code. The first scheduled run had done its work when a thread of one of the compiled
    libraries, still going while Python shut down, aborted it (exit code 134), and the job failed."""
    code = 0
    try:
        run(*args)
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else int(e.code is not None)
        if isinstance(e.code, str):
            print(e.code, file=sys.stderr)
    except BaseException:
        traceback.print_exc()
        code = 1
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)


if __name__ == "__main__":
    leave(main, sys.argv[1:])
