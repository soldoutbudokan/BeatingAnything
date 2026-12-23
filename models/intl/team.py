"""National sides: recent squad, likely XI by conditions, batting order and bowling plan.

Before anything is announced a side is expected to keep its last XI when it has just played, and otherwise to pick its
usual XI: the eleven it picked most over its last matches, recent ones counting more. Until December 2026 a fixture used
the side's last XI in the same part of the world, up to two years old; that named fewer of the players who played, in
both formats and at every range (models/intl/backtest/lineups.py). Those XIs are still exported, for the page to show.
"""
# %% imports
import json

import numpy as np
import pandas as pd

from models.intl.config import FORMATS, REGION, TEAM_SHORT

SQUAD_MONTHS = 30      # squad = everyone who appeared in this window
REGION_MONTHS = 24     # a conditions-specific XI older than this is not shown
USUAL_MATCHES = 30     # the usual XI counts selections over this many matches ...
USUAL_HALF_LIFE = 2.0  # ... weighted by recency (in matches)
FRESH_DAYS = {"odi": 10, "test": 30}   # a side that played this few days before a fixture is expected to keep its last XI
BOWLS = {"odi": (3.0, 5), "test": (0.10, 4)}   # (overs a match or share of the side's overs that make a regular bowler, how many an XI needs)
USAGE_MATCHES = 30     # bowling usage is read from the side's last matches
USAGE_HALF_LIFE = 6.0  # ... weighted by recency (in matches)
OWN_TESTS = 10         # a man the side has not picked lately bowls his mean share over this many Tests of his own ...
OWN_YEARS = 8          # ... the last of them within this many years
NEW_BOWLER = 0.2       # Tests: share of the overs given to a man with no record at all who bats at eight or lower
NEW_OVERS = [2.0, 4.5, 1.5]      # ODIs: usual overs by phase of a bowler with no record at all


# %% who plays


def usual_xi(sheets, bowlers=(), need=0):
    """The eleven a side picked most over its last USUAL_MATCHES team sheets (lists of ids, oldest first), a sheet
    USUAL_HALF_LIFE matches older counting half. With fewer than `need` of `bowlers` among them, the least picked of the
    others make way for the most picked bowlers left out."""
    w = {}
    for k, xi in enumerate(reversed(sheets[-USUAL_MATCHES:])):
        for p in xi[:11]:
            w[p] = w.get(p, 0.0) + 0.5 ** (k / USUAL_HALF_LIFE)
    rank = sorted(w, key=lambda p: -w[p])
    xi, rest = rank[:11], [p for p in rank[11:] if p in bowlers]
    while rest and sum(p in bowlers for p in xi) < need:
        out = [p for p in xi if p not in bowlers][-1]
        xi[xi.index(out)] = rest.pop(0)
    return xi


def expected_lineup(team, date, key):
    """The line-up a side is expected to field on `date` (YYYY-MM-DD) before anything is announced: its last XI when it
    played within FRESH_DAYS of it, else its usual XI."""
    gap = (pd.Timestamp(date) - pd.Timestamp(team["last_match"])).days
    return team["default"] if gap <= FRESH_DAYS[key] else team.get("usual") or team["default"]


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


def fallback_usage(fmt, opm_other, spin):
    """Usage guess for a bowler with no record in this format, from his overs per match in the other one."""
    if not opm_other or opm_other < 1.0:
        return None
    if fmt.key == "odi":
        tot = float(np.clip(opm_other / 3.5, 0, 10))
        mix = (0.05, 0.85, 0.10) if spin else (0.25, 0.50, 0.25)
        return [tot * x for x in mix]
    sh = float(np.clip(opm_other / 50.0, 0, 0.3))
    mix = (0.3, 1.3, 1.2) if spin else (1.3, 0.9, 0.9)
    return [sh * x for x in mix]


def bowling_usage(tm, by_match, team_ph, team, key):
    """{bowler: [phase 0, 1, 2]} over the side's last USAGE_MATCHES of tm (its matches with their xi, oldest first), recent
    ones counting more, for the matches each man played: overs a match for ODIs, the share of the side's overs in the phase
    for Tests. by_match, team_ph: balls by match, side, (bowler,) phase, as phase_balls gives them."""
    use = tm.tail(USAGE_MATCHES).reset_index(drop=True)
    wt = {mid: 0.5 ** ((len(use) - 1 - k) / USAGE_HALF_LIFE) for k, mid in enumerate(use["match_id"])}
    played = {}
    for r in use.itertuples():
        for pid in r.xi:
            played[pid] = played.get(pid, 0.0) + wt[r.match_id]
    bm = by_match[(by_match["bowl_team"].astype(str) == team) & by_match["match_id"].isin(wt)]
    tp = team_ph[(team_ph["bowl_team"].astype(str) == team) & team_ph["match_id"].isin(wt)]
    bm = bm.merge(tp[["match_id", "phase", "tb"]], on=["match_id", "phase"])
    bm["x"] = (bm["balls"] / 6.0 if key == "odi" else bm["balls"] / bm["tb"]) * bm["match_id"].map(wt)
    num = bm.groupby(["bowler", "phase"])["x"].sum().unstack(fill_value=0.0).reindex(columns=[0, 1, 2], fill_value=0.0)
    out = {pid: [0.0, 0.0, 0.0] for pid in played}   # picked and never given the ball
    out.update({pid: (num.loc[pid] / max(played.get(pid, 0.0), 1e-9)).tolist() for pid in num.index})
    return out


def usual_share(side_usage, own, odi_overs, spin, slot):
    """[new ball, middle, old ball] weight of a man in a Test plan, or None when he is not expected to bowl: his share of the
    side's overs in its recent matches (side_usage; None when it has not picked him lately, zeros when it has and he did not
    bowl); else his mean share over his own last Tests (own; None without any); else his overs a match in ODIs, scaled; else
    NEW_BOWLER when he has no record at all and bats at eight or lower (slot, 1 to 11)."""
    if side_usage is not None:
        return list(side_usage) if sum(side_usage) > 0 else None
    if own is not None and sum(own) > 0:
        return list(own)
    f = fallback_usage(FORMATS["test"], odi_overs, spin)
    if f is None and own is None and slot >= 8:
        f = [NEW_BOWLER] * 3
    return f


def own_shares(m, by_match, team_ph, since=None):
    """{man: [phase 0, 1, 2] share of his side's overs, the mean over his last OWN_TESTS matches}, those he did not bowl in
    counting nothing; for men who played since `since`. m: matches with their xi lists by side, oldest first."""
    tot = {(i, str(t), p): n for i, t, p, n in team_ph.itertuples(index=False)}
    got = {}
    for i, t, b, p, n in by_match.itertuples(index=False):
        got.setdefault((i, b), [0.0, 0.0, 0.0])[p] = n / tot[i, str(t), p]
    out, last = {}, {}
    for r in m.itertuples():
        for t, xi in json.loads(r.players).items():
            if (r.match_id, t, 0) not in tot:
                continue
            for p in xi[:11]:
                out.setdefault(p, []).append(got.get((r.match_id, p), [0.0, 0.0, 0.0]))
                last[p] = r.date
    return {p: np.mean(v[-OWN_TESTS:], 0).tolist() for p, v in out.items() if since is None or last[p] >= since}


def with_ground(plan, spin, factors, region, home):
    """A Test plan's shares {id: [3]} with the spinners' multiplied by the factors of a region (models/intl/plans.py), for the
    home side or a visitor. spin: id -> whether he bowls spin."""
    f = (factors or {}).get(region)
    if not f:
        return plan
    f = f["home" if home else "away"]
    return {p: [a * b for a, b in zip(u, f)] if spin(p) else u for p, u in plan.items()}


def phase_balls(lg):
    """(balls by match, side, bowler and phase; balls by match, side and phase) of the legal deliveries lg."""
    return (lg.groupby(["match_id", "bowl_team", "bowler", "phase"], observed=True).size().rename("balls").reset_index(),
            lg.groupby(["match_id", "bowl_team", "phase"], observed=True).size().rename("tb").reset_index())


# %% build


def build(key):
    fmt = FORMATS[key]
    m = pd.read_parquet(fmt.proc / "matches.parquet").sort_values(["date", "match_id"]).reset_index(drop=True)
    f = pd.read_parquet(fmt.proc / "frame.parquet",
                        columns=["match_id", "date", "inn", "phase", "bowler", "bowl_team", "legal", "batter", "bat_team",
                                 "bat_pos"])
    styles = pd.read_parquet(fmt.proc / "styles.parquet")
    okey = "test" if key == "odi" else "odi"
    opath = FORMATS[okey].proc / "frame.parquet"
    opm_other = {}
    if opath.exists():
        o = pd.read_parquet(opath, columns=["match_id", "bowler", "legal", "date"])
        o = o[o["legal"] & (o["date"] >= o["date"].max() - pd.DateOffset(months=36))]
        opm_other = (o.groupby(["bowler", "match_id"]).size().groupby(level=0).mean() / 6.0).to_dict()
    ref = m["date"].max()
    since = ref - pd.DateOffset(months=SQUAD_MONTHS)
    by_match, team_ph = phase_balls(f[f["legal"]])
    first = f.drop_duplicates(["match_id", "inn", "batter"])
    own = own_shares(m, by_match, team_ph, ref - pd.DateOffset(years=OWN_YEARS)) if key == "test" else {}
    teams = {}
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
            for pid in r.xi:
                a = app.setdefault(pid, [0, None])
                a[0] += 1
                a[1] = str(r.date.date())
        usage = bowling_usage(tm, by_match, team_ph, team, key)
        spin_of = lambda pid: bool(styles["bowl_group"].get(pid) == "spin")

        def plan_for(xi):
            q = {}
            if key == "test":
                for k, pid in enumerate(xi):
                    u = usual_share(usage.get(pid), own.get(pid), opm_other.get(pid), spin_of(pid), k + 1)
                    if u is not None:
                        q[pid] = u
                return share_plan(q) if q else []
            for pid in xi:
                u = usage.get(pid)
                if u is None or sum(u) <= 0:
                    u = fallback_usage(fmt, opm_other.get(pid), spin_of(pid))
                if u is not None and sum(u) > 0:
                    q[pid] = u
            q = {p: u for p, u in q.items() if sum(u) >= 0.3}
            top = sorted(q, key=lambda p: -sum(q[p]))[:8]
            return odi_plan(fmt, {p: q[p] for p in top}) if top else []

        def lineup(row, xi=None):
            xi = list(xi or row.xi)[:11]
            # batting order: mean order of appearance over each player's last ten innings for the side (cricsheet's
            # team sheet is not always in batting order); a player yet to bat goes after the rest, bowlers last
            key = {p: (float(pos[p]) if p in pos.index else 12.0 + sum(usage.get(p, [0, 0, 0])), k) for k, p in enumerate(xi)}
            order = sorted(xi, key=lambda p: key[p])
            return {"xi": xi, "order": order, "plan": plan_for(order if fmt.key == "test" else xi), "from_match": row.match_id, "date": str(row.date.date()),
                    "venue": row.venue, "country": row.country}

        tb = first[(first["bat_team"].astype(str) == team) & (first["date"] >= since)]
        pos = tb.groupby("batter")["bat_pos"].apply(lambda s: s.tail(10).mean())
        last = tm.iloc[-1]
        floor, need = BOWLS[key]
        most = usual_xi(list(tm["xi"]), {p for p, u in usage.items() if sum(u) / (3 if key == "test" else 1) >= floor}, need)
        usual = dict(lineup(last, most), from_match=None, venue=None, country=None)   # date: the last team sheet counted
        by_region = {}
        for reg in ("asia", "sena", "other"):
            rr = tm[(tm["region"] == reg) & (tm["date"] >= ref - pd.DateOffset(months=REGION_MONTHS))]
            if len(rr):
                by_region[reg] = lineup(rr.iloc[-1])
        squad = [{"id": pid, "apps": a[0], "last_app": a[1], "bat_pos": None if pid not in pos.index else round(float(pos[pid]), 1),
                  "usage": None if pid not in usage else [round(float(x), 3) for x in usage[pid]]}
                 for pid, a in sorted(app.items(), key=lambda kv: (-kv[1][0], kv[0]))]
        teams[team] = dict(name=team, short=TEAM_SHORT.get(team, team[:3].upper()), region=REGION.get(team, "other"),
                           matches=int(len(recent)), last_match=str(last.date.date()), default=lineup(last),
                           usual=usual, by_region=by_region, squad=squad)
        if key == "test":   # what men the side has not picked lately bowled in their own last Tests (nothing, for most batters)
            men = {p for xi in tm["xi"] for p in xi[:11]} & set(own)
            teams[team]["others"] = {p: [round(x, 3) for x in own[p]] for p in sorted(men - set(usage))}
    return teams


if __name__ == "__main__":
    import sys
    for k in (sys.argv[1:] or ["odi", "test"]):
        T = build(k)
        for t, d in T.items():
            print(k, d["short"], d["matches"], d["last_match"], len(d["squad"]), list(d["by_region"]),
                  [(p["id"],) + tuple(v for kk, v in p.items() if kk != "id") for p in d["default"]["plan"]][:8])
