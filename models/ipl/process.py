"""Process backtest: what would we have forecast with the information available at the time?

A forecast is made at an *information state*. Each state fixes what is known, and the lineup, batting order
and bowling plan fed to the simulator are projected from that alone:

  pre_news   team sheets unknown. The 12 are projected from each side's earlier matches (this season and
             last), minus anyone listed in the availability file as out by then. Toss unknown.
  post_toss  toss and both elevens are known (cricsheet). Order and bowling plan are still projected from earlier
             matches, and so is the Impact Player: at the toss a side only names five options, so the man who came
             on is taken out of the list and the projection fills his place.
  known_xi   the elevens as at post_toss, the toss unknown: what knowing the sides is worth by itself (models/intl/backtest/two_ways.py)
  hindsight  real order of appearance and real overs per phase (models/ipl/replay.py). Not available before
             the match; kept as the ceiling for what better lineup information could buy.

Ratings come from a model fitted before the season (sim_params files written by oos.py / the rolling fits), so
nothing in a forecast postdates the match. Market prices join on (match_id, state): see market/prices.py.

python -m models.ipl.process 2026 [sim_params.json]
"""
# %% imports
import functools
import json
import sys

import numpy as np
import pandas as pd

from models.intl.nextin import OF, arrivals
from models.intl.orders import looseness
from models.ipl import captain, newmen
from models.ipl.config import PROC, STATIC, twelve
from models.ipl.prep import home_sides
from models.ipl.sim import Params, sim_match
from models.ipl.team import canon_team, integer_plan, nationality

AVAIL = STATIC / "availability.csv"   # match_date, team, player_id, status (out|in), known_at (UTC), source
PREV_SEASON_WEIGHT = 0.3              # last season's appearances count this much (squads turn over)
HALF_LIFE_MATCHES = 5.0
N_SIMS = 4000
QS = (5, 25, 50, 75, 95)              # the points of the first innings' range that a forecast quotes
WORK_HALF_LIFE, WORK_PREV = 10.0, 0.5  # usual overs: an IPL match counts half as much every ten back, last season's half again
WORK_DAYS = 730                       # the other T20s behind the usual overs of a man without an IPL match in the window
# the newer design's sides (chosen on 2015-18: 9.28 of the eleven named right before the team news against 8.73 by the older rule, and the
# first seven 0.72 of a place off, both elevens known, against 0.88)
LAST_FIRST = 0.5                      # half-life in matches of an appearance: the last side first, then the one before it
# before a side's first match of a season its last eleven says less: HALF_LIFE_MATCHES names 5.94 right of it against 5.64 (69 sides, 2010 to 2018)
# places: last season's count a fifth, a third of that for another side; his mean in all T20s of four years as much as 0.6 of a match
PLACE_HALF_LIFE, PLACE_PREV, PLACE_OTHER, PLACE_USUAL, PLACE_DAYS = 2.0, 0.2, 0.3, 0.6, 1460
NEWCOMER_SPLIT = (0.30, 0.45, 0.25)   # powerplay, middle, death shares of a man with no T20 record
NEWS_BY = pd.Timedelta(hours=7)       # UTC, on the day: three hours before the earlier match of a double-header


def side_size(year):
    """How many players a side can use in a match of season `year`: twelve under the Impact Player rule."""
    return 12 if twelve("IPL", f"{year}-04-15") else 11


# %% history tables (IPL only)


class History:
    def __init__(self):
        m = pd.read_parquet(PROC / "matches.parquet")
        m = m[m["comp"] == "IPL"].sort_values(["date", "match_id"]).reset_index(drop=True)
        m["year"] = m["date"].dt.year
        for c in ("team1", "team2", "winner", "toss_winner"):
            m[c] = m[c].map(canon_team)
        self.m = m
        rows = []
        for r in m.itertuples():
            for team, ids in json.loads(r.players).items():
                rows += [(r.match_id, r.date, r.year, canon_team(team), i) for i in ids]
        self.apps = pd.DataFrame(rows, columns=["match_id", "date", "year", "team", "id"])
        # the side's Impact Player where one came on: nobody outside the dressing room knows him at the toss
        s = pd.read_parquet(PROC / "impact_subs.parquet")
        self.subs = {}
        for mid, team, pid in zip(s["match_id"], s["team"], s["player_in"]):
            self.subs.setdefault((str(mid), canon_team(team)), set()).add(pid)
        f = pd.read_parquet(PROC / "frame.parquet",
                            columns=["match_id", "comp", "date", "innings", "inn", "phase", "batter", "non_striker", "bowler", "bat_pos",
                                     "bat_team", "legal", "legal_before", "wkts_before", "runs_total"])
        self.work = workload(pd.read_parquet(PROC / "matches.parquet", columns=["match_id", "date", "comp", "players"]), f)
        f = f[f["comp"] == "IPL"]
        self.pos = f.drop_duplicates(["match_id", "batter"])[["match_id", "date", "batter", "bat_pos"]]
        i1 = f[f["innings"] == 1]
        self.bat_first = i1.drop_duplicates("match_id").set_index("match_id")["bat_team"].astype(str).map(canon_team)
        self.t1 = i1.groupby("match_id")["runs_total"].sum()
        self.home = home_sides(m.assign(comp_season="IPL|" + m["year"].astype(str)))      # the fixture list says it before the season
        self.cov = pd.read_parquet(PROC / "covariates.parquet")
        self.words, self.style, self.born = None, None, {}      # what is known of men without a record (models/ipl/newmen.py): set for the newer design
        self.nat, _ = nationality(pd.read_parquet(PROC / "matches.parquet"))
        self.avail = (pd.read_csv(AVAIL, dtype=str, parse_dates=["match_date", "known_at"]) if AVAIL.exists()
                      else pd.DataFrame(columns=["match_date", "team", "player_id", "status", "known_at", "source"]))

    @functools.cached_property
    def places(self):
        """Where and when each man came in (`places`), shortened matches left out, as in the choice of the next man (models/ipl/nextin.py)."""
        f = pd.read_parquet(PROC / "frame.parquet", columns=["match_id", "comp", "date", "innings", "inn", "batter", "non_striker", "bat_team", "legal_before", "wkts_before", "reduced"])
        return places(f[~f["reduced"]])

    def overseas(self, pid):
        return pid in self.nat.index and self.nat[pid] != "India"

    def unavailable(self, team, date, as_of=None):
        a = self.avail[(self.avail["team"] == team) & (self.avail["match_date"] == date) & (self.avail["status"] == "out")]
        if as_of is not None:
            a = a[a["known_at"] <= as_of]
        return set(a["player_id"])


def workload(m, f):
    """{player: (dates, whether the match was in the IPL, overs bowled in the powerplay, middle overs and death)} over every
    T20 he took part in, by date. m: matches with their player lists; f: their deliveries."""
    a = pd.DataFrame([(r.match_id, r.date, r.comp == "IPL", i) for r in m.itertuples() if isinstance(r.players, str)
                      for ids in json.loads(r.players).values() for i in ids], columns=["match_id", "date", "ipl", "id"])
    ov = f[f["legal"]].groupby(["match_id", "bowler", "phase"], observed=True).size().unstack(fill_value=0)
    ov = ov.reindex(columns=[0, 1, 2], fill_value=0) / 6
    a = a.join(ov, on=["match_id", "id"]).fillna({0: 0.0, 1: 0.0, 2: 0.0}).sort_values(["date", "match_id"], kind="stable")
    return {i: (g["date"].to_numpy("datetime64[D]"), g["ipl"].to_numpy(bool), g[[0, 1, 2]].to_numpy(float)) for i, g in a.groupby("id")}


def places(f):
    """{player: (dates, whether the match was in the IPL, places he came in at, sides, share of the twenty overs gone when he did)} over every T20 in
    which he came in to bat, by date."""
    p = arrivals(f[f["innings"] <= 2])
    p = p.assign(place=p.groupby(["match_id", "inn"]).cumcount() + 1.0, ipl=p["match_id"].isin(f["match_id"][f["comp"].astype(str) == "IPL"].astype(str).unique()),
                 side=p["side"].map({t: canon_team(t) for t in p["side"].unique()})).sort_values(["date", "match_id"], kind="stable")
    return {i: (g["date"].to_numpy("datetime64[D]"), g["ipl"].to_numpy(bool), g["place"].to_numpy(), g["side"].to_numpy(str), np.minimum(g["balls"].to_numpy(float) / OF["t20"], 1.0))
            for i, g in p.groupby("man", observed=True)}


# %% lineup projection from earlier matches only


def usual_spot(places, pid, team, date, year):
    """(place, share of the innings gone) at which a man usually comes in: the mean over his IPL matches of this season and last, lately and for this
    side above all, with some weight on his mean in all T20s of the four years before (or of his career); and how far his last places in T20s lie apart
    (orders.looseness). None if he has never batted."""
    if pid not in places:
        return None
    day = np.datetime64(pd.Timestamp(date), "D")
    d, ipl, place, side, when = places[pid]
    i = int(np.searchsorted(d, day))
    if not i:
        return None
    d, ipl, side, x = d[:i], ipl[:i], side[:i], np.stack([place[:i], when[:i]])
    y = d.astype("datetime64[Y]").astype(int) + 1970
    k = ipl & (y >= year - 1)
    n, late = int(k.sum()), d >= day - PLACE_DAYS
    w = 0.5 ** ((n - 1 - np.arange(n)) / PLACE_HALF_LIFE) * np.where(y[k] == year, 1.0, PLACE_PREV * np.where(side[k] == team, 1.0, PLACE_OTHER))
    out = (x[:, k] @ w + PLACE_USUAL * x[:, late if late.any() else slice(None)].mean(1)) / (w.sum() + PLACE_USUAL)
    return float(out[0]), float(out[1]), looseness(place[:i])


def usual_overs(work, pid, date, year):
    """[powerplay, middle, death] overs a match for one man: the mean over his IPL matches of this season and last, those in
    which he did not bowl included, recent ones counting more. A man without one gets his overs per appearance in the T20s of
    the two years before; None if he has no such match either."""
    day = np.datetime64(pd.Timestamp(date), "D")
    d, ipl, ov = work.get(pid, (np.array([], "datetime64[D]"), np.array([], bool), np.zeros((0, 3))))
    y = d.astype("datetime64[Y]").astype(int) + 1970
    k = ipl & (d < day) & (y >= year - 1)
    if k.any():
        n = int(k.sum())
        w = 0.5 ** ((n - 1 - np.arange(n)) / WORK_HALF_LIFE) * np.where(y[k] == year, 1.0, WORK_PREV)
        return ((w[:, None] * ov[k]).sum(0) / w.sum()).tolist()
    k = (d < day) & (d >= day - WORK_DAYS)
    return ov[k].mean(0).tolist() if k.any() else None


def newcomers_overs(q):
    """Fill in the men with no T20 record (None in q): they share, up to three and a half overs each, what the others leave of
    the twenty. A side does not go in short of bowling, so a gap in the known men's overs is a sign that the newcomer bowls."""
    blank = [p for p, v in q.items() if v is None]
    short = 20.0 - sum(min(4.0, sum(v)) for v in q.values() if v is not None)
    each = min(3.5, short / len(blank)) if blank and short > 1.5 else 0.0
    return {p: [each * s for s in NEWCOMER_SPLIT] if v is None else v for p, v in q.items()}


def project(H, team, date, year, fixed=None, unavailable=frozenset(), fill=False, over=False):
    """Returns {order, coming, plan, attack, xii, n_prior} or None when the side has no earlier match to go on: the batting order with what `usual_spot`
    says of each man (None for one without a T20 innings), by which the next man is chosen (models/ipl/nextin.py), whole overs by phase
    for a fixed list of bowlers, and the usual overs a captain goes by (models/ipl/captain.py). fixed: the players who
    took part, if known; fill completes such a list to twelve with the side's next most-used available players. Before the
    Impact Player rule (2023) a side is eleven. over: season `year` is over and the match is the next one's first."""
    size, word = side_size(year), getattr(H, "words", None)                      # word: the newer design's
    a = H.apps[(H.apps["date"] < date) & H.apps["year"].isin([year, year - 1])]
    mine = a[a["team"] == team]
    chosen = [] if fixed is None else list(fixed)
    mids = mine.drop_duplicates("match_id")[["match_id", "year"]].reset_index(drop=True)
    if fixed is None and not len(mids):
        return None
    if len(mids) and (fixed is None or (fill and len(chosen) < size)):
        n = len(mids)
        half, prev = (HALF_LIFE_MATCHES, PREV_SEASON_WEIGHT) if word is None else (HALF_LIFE_MATCHES if over or mids["year"].iloc[-1] < year else LAST_FIRST, 1.0)
        w = 0.5 ** ((n - 1 - np.arange(n)) / half) * np.where(mids["year"] == year, 1.0, prev)
        wapps = mine["match_id"].map(dict(zip(mids["match_id"], w))).groupby(mine["id"]).sum()
        # a player whose latest appearance this season is for another side has moved
        last_team = a[a["year"] == year].drop_duplicates("id", keep="last").set_index("id")["team"]
        gone = set(last_team.index[last_team != team]) | set(unavailable)
        nos = sum(int(H.overseas(pid)) for pid in chosen)
        for pid in wapps.sort_values(ascending=False).index:
            if len(chosen) == size:
                break
            if pid in chosen or pid in gone or (H.overseas(pid) and nos >= 4):
                continue
            chosen.append(pid)
            nos += int(H.overseas(pid))
    n_prior = int((mids["year"] == year).sum())
    # batting position and overs per phase: each player's own IPL matches this season and last, any side
    q = {pid: usual_overs(H.work, pid, date, year) for pid in chosen}
    q = newcomers_overs(q) if word is None else newmen.overs(q, word)
    tot = {p: sum(v) for p, v in q.items()}
    if word is None:
        win = a[a["id"].isin(chosen)]
        pos = H.pos[H.pos["match_id"].isin(win["match_id"]) & H.pos["batter"].isin(chosen)].groupby("batter")["bat_pos"].mean()
        sortpos = {p: pos.get(p, H.cov["bat_pos_med"].get(p, np.nan)) for p in chosen}
        sortpos = {p: v if pd.notna(v) else 12 + (4 - tot[p]) for p, v in sortpos.items()}
    else:
        spot = {p: usual_spot(H.places, p, team, date, year) for p in chosen}
        sortpos = {p: newmen.place(word.get(p)) if v is None else v[0] for p, v in spot.items()}
    order12 = sorted(chosen, key=lambda p: sortpos[p] if word is None else (sortpos[p], p))      # the list itself is in the order of the match
    if len(order12) > 11:  # the 12th bowls but does not bat: lowest-ordered frontline bowler
        cand = [p for p in reversed(order12) if tot[p] >= 2.0]
        drop = cand[0] if cand else order12[-1]
        order = [p for p in order12 if p != drop]
    else:
        order = order12
    while len(order) < 11:
        order.append(order[-1])
    coming = None if word is None else [[sortpos[p], *(spot[p][1:] if spot[p] else (None, None))] for p in order[:11]]
    bowlers = sorted((p for p in chosen if tot[p] > 0.2), key=lambda p: -tot[p])[:7]
    if not bowlers:
        bowlers = order12[-5:]
        q.update({p: [1.2, 1.8, 1.0] for p in bowlers})
    plan = [{"id": p, "pp": v[0], "mid": v[1], "death": v[2]} for p, v in integer_plan({p: q[p] for p in bowlers}).items()
            if sum(v) > 0]
    return {"order": order[:11], "coming": coming, "plan": plan, "attack": [{"id": p, "usual": q[p]} for p in captain.attack(q)], "xii": chosen, "n_prior": n_prior}


# %% forecasts


def forecast(P, H, r, state, n=N_SIMS, seed=0):
    """One match in one information state. After the toss each side is its eleven, and the projection names the Impact Player."""
    actual = {canon_team(t): ids for t, ids in json.loads(r.players).items()}
    sides, over = {}, {}
    for t in (r.team1, r.team2):
        came_on = H.subs.get((str(r.match_id), t), set())
        fixed = [i for i in actual.get(t, []) if i not in came_on] or None if state in ("post_toss", "known_xi") else None
        s = project(H, t, r.date, r.year, fixed=fixed, unavailable=H.unavailable(t, r.date, r.date + NEWS_BY), fill=True)
        if s is None:
            return None
        sides[t] = s
        over[t] = len(set(s["xii"]) & set(actual.get(t, []))) / max(len(s["xii"]), 1)
    A, B = ({"name": t, **{k: sides[t][k] for k in ("order", "coming", "plan", "attack")}} for t in (r.team1, r.team2))
    if getattr(H, "words", None) is not None:
        plans = [(s["order"], [*s["plan"], *s["attack"]]) for s in sides.values()]
        P.new = {p: x for order, plan in plans for p, x in
                 newmen.records(P, order, plan, *H.style, newmen.ages(H.born, [*order, *(b["id"] for b in plan)], r.date)).items()}
    first = H.bat_first.get(r.match_id)
    bf = None if state in ("pre_news", "known_xi") else ("A" if first == r.team1 else "B")
    home = {r.team1: "A", r.team2: "B"}.get(H.home.get(r.match_id)) if P.raw.get("ha") is not None else None
    res = sim_match(P, A, B, r.venue, n=n, seed=seed, bat_first=bf, home=home)
    parts = res.get("parts", [res])
    t1 = np.concatenate([p[p["first"][0]]["score"] for p in parts])
    return {"p_team1": float(res["winA"].mean()), "overlap1": over[r.team1], "overlap2": over[r.team2],
            "n_prior1": sides[r.team1]["n_prior"], "n_prior2": sides[r.team2]["n_prior"],
            "t1_mean": float(t1.mean()), **{f"q{q:02d}_t1": float(x) for q, x in zip(QS, np.percentile(t1, QS))}}


def run(year, params_path):
    H = History()
    P = Params.load(params_path)
    ms = H.m[(H.m["year"] == year) & (H.m["result"].isin(["win", "tie"])) & (~H.m["reduced"])]
    rows = []
    for k, r in enumerate(ms.itertuples()):
        for state in ("pre_news", "post_toss"):
            fc = forecast(P, H, r, state, seed=10 * k + (state == "post_toss"))
            if fc is None:
                continue
            rows.append(dict(match_id=r.match_id, date=r.date, year=year, team1=r.team1, team2=r.team2, venue=r.venue,
                             state=state, team1_won=0.5 if not r.winner else float(r.winner == r.team1),
                             team1_bat_first=float(H.bat_first.get(r.match_id) == r.team1),
                             t1_actual=float(H.t1.get(r.match_id, np.nan)), **fc))
    out = pd.DataFrame(rows)
    out.to_parquet(PROC / f"process_{year}.parquet", index=False)
    return out


# %% scoring


def logloss(p, y):
    p = np.clip(np.asarray(p, float), 1e-3, 1 - 1e-3)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def summary(d, ref=None):
    """Per state: n, log loss, log loss minus the reference forecast (default 0.5) with a paired SE, lineup
    overlap, and first-innings bias (post_toss only: the side batting first is known)."""
    rows = []
    for s, x in d.groupby("state", sort=False):
        ll = logloss(x["p_team1"], x["team1_won"])
        r = logloss(x[ref] if ref else np.full(len(x), 0.5), x["team1_won"])
        rows.append(dict(state=s, n=len(x), logloss=ll.mean(), ref_logloss=r.mean(), diff=(ll - r).mean(),
                         diff_se=(ll - r).std(ddof=1) / np.sqrt(len(x)),
                         fav_won=float(((x["p_team1"] > 0.5) == (x["team1_won"] > 0.5)).mean()),
                         xii_overlap=float(x[["overlap1", "overlap2"]].to_numpy().mean()),
                         t1_bias=float((x["t1_mean"] - x["t1_actual"]).mean()) if s != "pre_news" else np.nan))
    return pd.DataFrame(rows)


if __name__ == "__main__":
    yr = int(sys.argv[1])
    path = sys.argv[2] if len(sys.argv) > 2 else PROC / ("sim_params_holdout.json" if yr == 2026 else f"sim_params_roll_{yr}.json")
    d = run(yr, path)
    pd.set_option("display.width", 200)
    print(summary(d).round(4).to_string(index=False))
