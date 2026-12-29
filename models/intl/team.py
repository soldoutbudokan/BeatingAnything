"""National sides: recent squad, likely XI by conditions, batting order and bowling plan.

Before anything is announced a side is expected to keep its last XI when it has just played, and otherwise to pick its
usual XI: the eleven it picked most over its last matches, recent ones counting more. Until December 2026 a fixture used
the side's last XI in the same part of the world, up to two years old; that named fewer of the players who played, in
both formats and at every range (models/intl/backtest/lineups.py). Those XIs are still exported, for the page to show.
Since December 29, 2026 the usual XI has the balance of spin and pace of the part of the world it is picked for (`balanced`).
"""
# %% imports
import json

import numpy as np
import pandas as pd

from models.intl import orders, workload
from models.intl.config import FORMATS, REGION, TEAM_SHORT

SQUAD_MONTHS = 30      # squad = everyone who appeared in this window
REGION_MONTHS = 24     # a conditions-specific XI older than this is not shown
USUAL_MATCHES = 30     # the usual XI counts selections over this many matches ...
USUAL_HALF_LIFE = 2.0  # ... weighted by recency (in matches)
FRESH_DAYS = {"odi": 10, "test": 30}   # a side that played this few days before a fixture is expected to keep its last XI
BOWLS = {"odi": (3.0, 5), "test": (0.10, 4)}   # (overs a match or share of the side's overs that make a regular bowler, how many an XI needs)


# How many spinners an XI needs, by the part of the world (python -m models.intl.backtest.lineups balance): the mean of the side's own matches there in the
# five years before, one two matches older counting half, with the mean of all sides as much at home there, or as far from it, as one match more
SPINNER = {"test": 0.10, "odi": 0.06}      # share of the side's overs that makes a spinner one of its bowlers in a match
MARGIN = {"test": 0.5, "odi": 1.0}         # how far from that mean an XI may be before a man makes way
BALANCED = ("test",)                       # in ODIs the change names no more of the men who play (7.41 of 7.43), so the usual XI stays there
SPIN_YEARS, SPIN_HALF, SPIN_ALL = 5, 2.0, 1.0


# %% who plays


def picked(sheets):
    """{man: weight}: how much a side has picked him over its last USUAL_MATCHES team sheets (lists of ids, oldest first), a sheet
    USUAL_HALF_LIFE matches older counting half."""
    w = {}
    for k, xi in enumerate(reversed(sheets[-USUAL_MATCHES:])):
        for p in xi[:11]:
            w[p] = w.get(p, 0.0) + 0.5 ** (k / USUAL_HALF_LIFE)
    return w


def most_picked(w, bowlers=(), need=0):
    """The eleven a side picked most (w: picked). With fewer than `need` of `bowlers` among them, the least picked of the others make way
    for the most picked bowlers left out."""
    rank = sorted(w, key=lambda p: -w[p])
    xi, rest = rank[:11], [p for p in rank[11:] if p in bowlers]
    while rest and sum(p in bowlers for p in xi) < need:
        out = [p for p in xi if p not in bowlers][-1]
        xi[xi.index(out)] = rest.pop(0)
    return xi


def usual_xi(sheets, bowlers=(), need=0):
    """The eleven a side picked most over its last team sheets."""
    return most_picked(picked(sheets), bowlers, need)


def spinners(f, spins, key):
    """{(match, side): how many spinners bowled SPINNER of its overs}, from deliveries. spins: man -> whether he bowls spin."""
    n = f[f["legal"]].groupby(["match_id", "bowl_team", "bowler"], observed=True).size()
    share = (n / n.groupby(level=[0, 1]).transform("sum")).reset_index(name="s")
    share["k"] = (share["s"] >= SPINNER[key]) & share["bowler"].map(lambda p: bool(spins(p)))
    k = share.groupby(["match_id", "bowl_team"], observed=True)["k"].sum()
    return {(str(i), str(t)): int(v) for (i, t), v in k.items()}


def spin_wanted(t, side, region, date):
    """The mean number of spinners `side` is expected to pick in `region` before `date`, or None. t: one row per side and match in order of date (date,
    region, side, n: its spinners there)."""
    t = t[(t["date"] < date) & (t["date"] >= date - pd.DateOffset(years=SPIN_YEARS)) & (t["region"] == region)]
    at_home = lambda s: REGION.get(s, "other") == region
    own, every = t.loc[t["side"] == side, "n"].to_numpy(float)[::-1], t.loc[t["side"].map(at_home) == at_home(side), "n"]
    if not len(every):
        return None
    w = 0.5 ** (np.arange(len(own)) / SPIN_HALF)
    return float((w @ own + SPIN_ALL * every.mean()) / (w.sum() + SPIN_ALL))


def balanced(xi, w, bowlers, spins, wanted, key):
    """An XI (most_picked) with the least picked regular bowler of one kind, spin or pace, making way for the most picked of the other left out, until it
    is within MARGIN of the spinners wanted. w: picked; bowlers: the side's regular bowlers."""
    xi, rank = list(xi), sorted(w, key=lambda p: -w[p])
    rest = [p for p in rank if p in bowlers and p not in xi]
    while wanted is not None:
        n = sum(p in bowlers and bool(spins(p)) for p in xi)
        more = wanted - n >= MARGIN[key]
        if not more and n - wanted < MARGIN[key]:
            break
        out = [p for p in rank if p in xi and p in bowlers and bool(spins(p)) != more]
        new = [p for p in rest if bool(spins(p)) == more]
        if not out or not new:
            break
        xi[xi.index(out[-1])] = new[0]
        rest.remove(new[0])
    return xi


def regulars(usage, key):
    """The regular bowlers among men whose usual overs are known ({man: [3]}, overs or shares of the side's by phase), and how many an XI needs."""
    floor, need = BOWLS[key]
    return {p for p, u in usage.items() if sum(u) / (3 if key == "test" else 1) >= floor}, need


def expected_lineup(team, date, key, region=None):
    """The line-up a side is expected to field on `date` (YYYY-MM-DD) before anything is announced: its last XI when it
    played within FRESH_DAYS of it, else its usual XI, either of them for `region` if it differs there."""
    gap = (pd.Timestamp(date) - pd.Timestamp(team["last_match"])).days
    if gap <= FRESH_DAYS[key]:
        return (team.get("default_in") or {}).get(region) or team["default"]
    return (team.get("usual_in") or {}).get(region) or team.get("usual") or team["default"]


def elsewhere(xi, here, w, bowlers, spins, wanted, key):
    """{region: XI}: the last XI of a side with the balance of spin and pace of another part of the world than the one it was picked for (`here`), where
    that changes it. In the same part of the world a side is expected to keep its XI: balancing it names fewer of the men who play."""
    there = {reg: balanced(xi, w, bowlers, spins, v, key) for reg, v in wanted.items() if reg != here}
    return {reg: x for reg, x in there.items() if set(x) != set(xi)}


# %% plans


def integer_plan(q, total=50, cap=10, targets=(10, 30, 10), ph_caps=(5, 10, 5)):
    """q: {id: [pp, mid, death] usual overs per match}. Whole overs per phase that fill `targets` with at most
    `cap` a bowler. Quotas follow the usual workload; death then powerplay then middle overs go to the bowler
    whose usual share of the phase most exceeds what he has been given."""
    ids = list(q)
    usual = np.array([sum(q[i]) for i in ids], float)
    share = np.array([np.array(q[i]) / max(sum(q[i]), 1e-9) for i in ids])
    want = np.minimum(usual, float(cap))
    t = np.zeros(len(ids), int)
    left = total
    for k in np.argsort(-want, kind="stable"):
        t[k] = min(int(np.round(want[k])), left)
        left -= t[k]
    while left > 0:
        ok = t < cap
        if not ok.any():
            break
        k = int(np.argmax(np.where(ok, want - t, -1e9)))
        t[k] += 1
        left -= 1
    alloc = np.zeros((len(ids), 3), int)
    for ph in (2, 0, 1):
        for _ in range(targets[ph]):
            free = (alloc.sum(1) < t) & (alloc[:, ph] < ph_caps[ph])
            if not free.any():
                free = (alloc.sum(1) < cap) & (alloc[:, ph] < ph_caps[ph])
                if not free.any():
                    break
            sc = np.where(free, share[:, ph] * t - alloc[:, ph] + 0.001 * t, -1e9)
            alloc[int(np.argmax(sc)), ph] += 1
    return [{"id": i, "pp": int(a[0]), "mid": int(a[1]), "death": int(a[2])} for i, a in zip(ids, alloc) if a.sum() > 0]


def usual_plan(q, targets=(10, 30, 10)):
    """q: {id: [pp, mid, death] usual overs a match}. The same in shares that fill every phase, to a tenth of an over: what the
    captain of the simulation goes by (sim_params.captain)."""
    s = np.array([q[i] for i in q], float)
    s = s / np.maximum(s.sum(0), 1e-9) * np.array(targets)
    return [{"id": i, "pp": round(float(a), 1), "mid": round(float(b), 1), "death": round(float(c), 1)} for i, (a, b, c) in zip(q, s) if a + b + c >= 0.05]


def odi_plan(fmt, q):
    """What the simulator goes by: usual overs where the captain chooses over by over, whole overs that fill fifty where it is a list."""
    return usual_plan(q) if fmt.captain else integer_plan(q)


def share_plan(q):
    """q: {id: [new, mid, old] share of the side's overs}. Percentages per ball phase that sum to 100."""
    ids = [i for i in q if max(q[i]) >= 0.01]
    a = np.array([q[i] for i in ids], float)
    a = 100 * a / np.maximum(a.sum(0, keepdims=True), 1e-9)
    return [{"id": i, "nb": round(float(r[0]), 1), "mid": round(float(r[1]), 1), "old": round(float(r[2]), 1)}
            for i, r in zip(ids, a)]


def plan_of(fmt, q):
    """The plan of a side from {man: [3] usual overs by phase (ODIs) or share of the side's overs in each phase (Tests)}."""
    men = workload.attack(q, fmt.key)
    q = {p: list(q[p]) for p in men}
    return [] if not men else odi_plan(fmt, q) if fmt.key == "odi" else share_plan(q)


def with_ground(plan, spin, factors, region, home):
    """A Test plan's shares {id: [3]} with the spinners' multiplied by the factors of a region (models/intl/plans.py), for the
    home side or a visitor. spin: id -> whether he bowls spin."""
    f = (factors or {}).get(region)
    if not f:
        return plan
    f = f["home" if home else "away"]
    return {p: [a * b for a, b in zip(u, f)] if spin(p) else u for p, u in plan.items()}


# %% build


def sheets_spun(m, n):
    """The table `spin_wanted` reads, from the matches and `spinners`."""
    rows = [(str(r.match_id), r.date, REGION.get(r.country, "other"), t) for r in m.itertuples() for t in (r.team1, r.team2)]
    t = pd.DataFrame([(*r, n[r[0], r[3]]) for r in rows if (r[0], r[3]) in n], columns=["match_id", "date", "region", "side", "n"])
    return t.sort_values(["date", "match_id"], kind="stable")


def build(key):
    fmt = FORMATS[key]
    m = pd.read_parquet(fmt.proc / "matches.parquet").sort_values(["date", "match_id"]).reset_index(drop=True)
    f = pd.read_parquet(fmt.proc / "frame.parquet",
                        columns=["match_id", "date", "inn", "phase", "bowler", "bowl_team", "legal", "batter", "bat_team",
                                 "bat_pos"] + (["whole"] if key == "odi" else []))
    styles = pd.read_parquet(fmt.proc / "styles.parquet")
    ref = m["date"].max()
    since = ref - pd.DateOffset(months=SQUAD_MONTHS)
    got, records, asof = workload.bowled(f, key), workload.on_record(), ref + pd.Timedelta(days=1)
    slots, teams = orders.Slots(f, records=records), {}
    spin_of = lambda pid: bool(styles["bowl_group"].get(pid) == "spin")
    spun = sheets_spun(m, spinners(f, spin_of, key))
    names = sorted(set(m.loc[m["date"] >= since, "team1"]) | set(m.loc[m["date"] >= since, "team2"]))
    for team in names:
        tm = m[(m["team1"] == team) | (m["team2"] == team)].reset_index(drop=True)
        recent = tm[tm["date"] >= since]
        if len(recent) < (2 if key == "test" else 3):
            continue
        lists = [json.loads(p).get(team, []) for p in tm["players"]]
        tm = tm.assign(xi=lists, region=tm["country"].map(REGION).fillna("other"))
        tm = tm[tm["xi"].map(len) >= 11].reset_index(drop=True)
        if not len(tm):
            continue
        # ---- squad
        app = {}
        for r in tm[tm["date"] >= since].itertuples():
            for pid in r.xi[:11]:
                a = app.setdefault(pid, [0, None])
                a[0] += 1
                a[1] = str(r.date.date())
        use = workload.recent([(r.xi[:11], got[str(r.match_id), team]) for r in tm.itertuples() if (str(r.match_id), team) in got])
        pos = {pid: slots.place(team, pid, asof) for pid in {*app, *use}}

        def expects(pid, place):
            """What he is expected to bowl when he bats at `place`."""
            return workload.usual(*use.get(pid, (0.0, np.zeros(3))), workload.expected(records.work(pid, asof, key), place, spin_of(pid), key))
        usage = {pid: expects(pid, round(slots.new(pid, asof) if v is None else v)) for pid, v in pos.items()}

        def lineup(row, xi=None):
            xi = list(xi or row.xi)[:11]
            order = slots.order(team, asof, xi)
            plan = plan_of(fmt, {p: expects(p, k + 1) for k, p in enumerate(order)})
            return {"xi": xi, "order": order, "plan": plan, "from_match": row.match_id, "date": str(row.date.date()),
                    "venue": row.venue, "country": row.country}

        last, w = tm.iloc[-1], picked(list(tm["xi"]))
        bowls = regulars(usage, key)
        most = most_picked(w, *bowls)
        plain = dict(from_match=None, venue=None, country=None)                      # date: the last team sheet counted
        usual = dict(lineup(last, most), **plain)
        wanted = {reg: spin_wanted(spun, team, reg, asof) for reg in ("asia", "sena", "other") if key in BALANCED}
        wanted = {reg: round(v, 3) for reg, v in wanted.items() if v is not None}
        there = {reg: balanced(most, w, bowls[0], spin_of, v, key) for reg, v in wanted.items()}
        usual_in = {reg: dict(lineup(last, xi), **plain) for reg, xi in there.items() if set(xi) != set(most)}
        default_in = {reg: dict(lineup(last, xi), balanced=True) for reg, xi in elsewhere(last.xi[:11], last.region, w, bowls[0], spin_of, wanted, key).items()}
        by_region = {}
        for reg in ("asia", "sena", "other"):
            rr = tm[(tm["region"] == reg) & (tm["date"] >= ref - pd.DateOffset(months=REGION_MONTHS))]
            if len(rr):
                by_region[reg] = lineup(rr.iloc[-1])
        squad = [{"id": pid, "apps": a[0], "last_app": a[1], "bat_pos": None if pos[pid] is None else round(pos[pid], 1),
                  "usage": [round(float(x), 3) for x in usage[pid]]}
                 for pid, a in sorted(app.items(), key=lambda kv: (-kv[1][0], kv[0]))]
        teams[team] = dict(name=team, short=TEAM_SHORT.get(team, team[:3].upper()), region=REGION.get(team, "other"),
                           matches=int(len(recent)), last_match=str(last.date.date()), default=lineup(last),
                           usual=usual, usual_in=usual_in, default_in=default_in, spinners=wanted, picked={p: round(x, 4) for p, x in w.items() if x >= .001}, by_region=by_region, squad=squad)
    return teams


if __name__ == "__main__":
    import sys
    for k in (sys.argv[1:] or ["odi", "test"]):
        T = build(k)
        for t, d in T.items():
            print(k, d["short"], d["matches"], d["last_match"], len(d["squad"]), list(d["by_region"]),
                  [(p["id"],) + tuple(v for kk, v in p.items() if kk != "id") for p in d["default"]["plan"]][:8])
