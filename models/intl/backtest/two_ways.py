"""The same held-out matches forecast two ways: with the elevens we would have guessed the day before, and with the elevens that played.

Both ways share the ratings (frozen before the match), the rules for batting orders and bowling plans, and the simulator's random numbers. The guess is
the live build's (models/intl/team.py): the last eleven of a side that played lately, else its usual eleven, in Tests with the spinners the part of
the world asks for; in the IPL the sides picked most lately (models/ipl/process.py). It is made from team sheets up to the day before, without news of
injuries or squads, which nobody kept: the live page, which reads announced squads, should guess a little better.

    python -m models.intl.backtest.two_ways sim test [fold ...]         the guessed way (the known way is the fold's sim_base)
    python -m models.intl.backtest.two_ways sim odi [fold ...]
    python -m models.intl.backtest.two_ways sim ipl [season ...]        the known way without the toss (the guessed way is pre_news)
    python -m models.intl.backtest.two_ways score                       data/backtest/two_ways/

Declared in reports/cricket-two-ways-2026-12-29.md before the run.
"""
# %% imports
import argparse
import json
import pickle

import numpy as np
import pandas as pd

from models.intl import config, orders, team, workload
from models.intl.backtest import confirm, folds, odi, scoring, simulate
from models.intl.backtest.lineups import sheets
from models.intl.config import FORMATS, FULL_MEMBERS, REGION

OUT = config.ROOT / "data" / "backtest" / "two_ways"
AHEAD = 1                      # days before the match on which the guess is made
SEASONS = tuple(range(2019, 2027))
SIMS = {"test": 3000, "odi": 4000}      # simulations a match, as in the known way's run
WAYS = ("guessed", "known")


# %% the guess
class Guess:
    """The eleven the live build would name for a side `ahead` days before a match, from the team sheets there were."""

    def __init__(self, key):
        P = FORMATS[key].proc
        self.key = key
        self.m = pd.read_parquet(P / "matches.parquet").sort_values(["date", "match_id"]).reset_index(drop=True)
        f = pd.read_parquet(P / "frame.parquet", columns=["match_id", "date", "inn", "bat_team", "batter", "bat_pos", "bowl_team", "bowler", "phase", "legal"] + (["whole"] if key == "odi" else []))
        spin = pd.read_parquet(P / "styles.parquet")["bowl_group"].eq("spin").to_dict()
        self.spins = lambda p: spin.get(p, False)
        self.got, self.records = workload.bowled(f, key), workload.on_record()
        self.slots = orders.Slots(f, records=self.records)
        self.spun = team.sheets_spun(self.m, team.spinners(f, self.spins, key))
        self.sheets = {}

    def regulars(self, t, past, asof):
        """The side's regular bowlers as the live build has them on `asof` (team.build)."""
        use = workload.recent([(xi, self.got[i, t]) for i, xi in zip(past["match_id"], past["xi"]) if (i, t) in self.got])
        usage = {}
        for p in set(use) | {p for xi in past["xi"].iloc[-team.USUAL_MATCHES:] for p in xi}:
            v = self.slots.place(t, p, asof)
            place = round(self.slots.new(p, asof) if v is None or np.isnan(v) else v)
            usage[p] = workload.usual(*use.get(p, (0.0, np.zeros(3))), workload.expected(self.records.work(p, asof, self.key), place, self.spins(p), self.key))
        return team.regulars(usage, self.key)

    def eleven(self, t, date, country, ahead=AHEAD):
        """None for a side without an earlier team sheet."""
        if t not in self.sheets:
            self.sheets[t] = sheets(self.m, t)
        x = self.sheets[t]
        known = date - pd.Timedelta(days=ahead)
        past = x[x["date"] <= known]
        if not len(past):
            return None
        region, fresh = REGION.get(country, "other"), (date - past["date"].iloc[-1]).days <= team.FRESH_DAYS[self.key]
        if fresh and (self.key not in team.BALANCED or past["region"].iloc[-1] == region):
            return list(past["xi"].iloc[-1])
        w, (bowl, need) = team.picked(list(past["xi"])), self.regulars(t, past, known + pd.Timedelta(days=1))
        xi = list(past["xi"].iloc[-1]) if fresh else team.most_picked(w, bowl, need)
        if self.key in team.BALANCED:
            xi = team.balanced(xi, w, bowl, self.spins, team.spin_wanted(self.spun, t, region, known + pd.Timedelta(days=1)), self.key)
        return xi if len(xi) == 11 else None


def guesses(key, lo, hi, g=None):
    """{(match, side): eleven} for the matches in [lo, hi)."""
    g = g or Guess(key)
    out = {}
    for r in g.m[(g.m["date"] >= lo) & (g.m["date"] < hi)].itertuples():
        for t in (r.team1, r.team2):
            xi = g.eleven(t, r.date, r.country)
            if xi is not None:
                out[str(r.match_id), t] = xi
    return out


def simulated(key, fl, procs=3, force=False):
    g = None
    for fold in fl:
        d = folds.fold_dir(confirm.NEW[key], fold)
        if (d / "sim_guessed.parquet").exists() and not force:
            continue
        g = g or Guess(key)
        named = guesses(key, *folds.window(fold), g)
        (d / "guessed.pkl").write_bytes(pickle.dumps(named))
        if key == "test":
            simulate.simulate_fold(confirm.NEW[key], fold, "guessed", n=SIMS[key], procs=procs, force=True, named=named)
        else:
            odi.simulate_fold(fold, confirm.NEW[key], "guessed", n=SIMS[key], procs=procs, force=True, named=named)


# %% one row a match
def intl(key, fl=confirm.ORDER):
    """Side A's chance if the match is decided, both ways, before the toss and after it, with Elo and as published; and how many of the 22 were guessed."""
    load = (lambda s: simulate.load_sims(confirm.NEW[key], s, fl)) if key == "test" else (lambda s: odi.load_sims(fl, confirm.NEW[key], s))
    x = {w: load(s).assign(match_id=lambda d: d["match_id"].astype(str)).set_index("match_id") for w, s in zip(WAYS, ("guessed", "base"))}
    ix = x["known"].index
    if set(ix) != set(x["guessed"].index) or (x["guessed"].loc[ix, "made_from"].to_numpy() != x["known"]["made_from"].to_numpy()).any():
        raise RuntimeError("the two ways are not the same matches from the same fits")
    s = pd.read_csv(confirm.OUT / key / "sized_matches.csv", dtype={"match_id": str}).set_index("match_id").loc[ix]
    d = s[["fold", "date", "A", "B", "home", "res", "y", "elo"]].copy()
    m = pd.read_parquet(FORMATS[key].proc / "matches.parquet", columns=["match_id", "players"])
    real, named = dict(zip(m["match_id"].astype(str), m["players"].map(json.loads))), {}
    for fold in fl:
        named.update(pickle.loads((folds.fold_dir(confirm.NEW[key], fold) / "guessed.pkl").read_bytes()))
    right = lambda i, t: len(set(named[i, t]) & set(real[i][t][:11])) if (i, t) in named else np.nan
    d["right"] = [right(i, a) + right(i, b) for i, a, b in zip(ix, d["A"], d["B"])]
    d["full"] = d["A"].isin(FULL_MEMBERS) & d["B"].isin(FULL_MEMBERS)
    blended = np.ones(len(d), bool) if key == "test" else ~d["full"].to_numpy()
    for w in WAYS:
        q = x[w].loc[ix]
        for pre, tag in (("p", w), ("q", f"{w}_toss")):
            p = scoring.two_way(q[f"{pre}_A"], q[f"{pre}_B"]) if key == "test" else odi.half_tie(q[f"{pre}_A"], q[f"{pre}_tie"])
            d[tag] = np.asarray(p, float)
            d[f"{tag}_published"] = np.where(blended, odi.blend(d[tag].to_numpy(), d["elo"].to_numpy()), d[tag])
        if key == "test":
            d[f"{w}_draw"] = q["p_draw"].to_numpy(float)
            d[f"{w}_three"] = scoring.ll3_each(q["p_A"].to_numpy(float), q["p_B"].to_numpy(float), q["p_draw"].to_numpy(float), d["res"].to_numpy())
    return d.reset_index().dropna(subset=["right"]).reset_index(drop=True)


def ipl(seasons=SEASONS):
    """team1's chance both ways before the toss, and with the elevens and the toss known."""
    from models.ipl.config import PROC
    a = pd.concat([pd.read_parquet(PROC / f"process_{y}_t20.parquet") for y in seasons])
    b = pd.concat([pd.read_parquet(PROC / f"process_{y}_t20_xi.parquet") for y in seasons])
    a, b = (d.assign(match_id=d["match_id"].astype(str)).set_index("match_id") for d in (a, b))
    g, k = a[a["state"] == "pre_news"], a[a["state"] == "post_toss"]
    if not set(g.index) <= set(b.index) or (b.loc[g.index, "made_from"].to_numpy() != g["made_from"].to_numpy()).any() or (b.loc[g.index, "sims"].to_numpy() != g["sims"].to_numpy()).any():
        raise RuntimeError("the two ways are not the same matches from the same fits")
    # a side without an earlier match, such as Gujarat and Lucknow at their first, cannot be guessed: that match is left out
    size = np.where(g["year"] >= 2023, 12, 11)
    d = pd.DataFrame(dict(date=g["date"].astype(str).str[:10], fold=g["year"], team1=g["team1"], team2=g["team2"], y=g["team1_won"].where(g["team1_won"].isin([0.0, 1.0])),
                          right=((g["overlap1"] + g["overlap2"]) * size).round(), guessed=g["p_team1"], known=b["p_team1"].reindex(g.index), known_toss=k["p_team1"].reindex(g.index)))
    return d.reset_index()


# %% prices
def priced(key, d):
    """d with `day`, the price of side A (team1) about a day before, and `close`, the last one, where there are any."""
    if key == "test":
        from models.intl.market import score
        c = score.consensus(score.orient(score.load_prices(state=None), d))
        c = c.pivot(index="match_id", columns="state", values="two").rename(columns={"h24": "day"})
        return d.merge(c[["day", "close"]].reset_index(), on="match_id", how="left")
    if key == "odi":
        s = odi.load_sims(confirm.ORDER, confirm.NEW["odi"], "base").assign(match_id=lambda x: x["match_id"].astype(str))
        d = d.merge(s[["match_id", "team1"]], on="match_id")
        c = odi.consensus(pd.read_csv(odi.PRICES, dtype={"match_id": str}))
        b = pd.read_csv(odi.PRICES.with_name("betbetter.csv"), dtype={"match_id": str}).set_index("match_id")
        if not (b["A"] == d.set_index("match_id")["A"].reindex(b.index)).all():
            raise RuntimeError("the closing prices have the sides of a match the other way round")
        d = d.merge(c[["match_id", "m_h24", "m_post_toss_any"]], on="match_id", how="left")
        late = odi.to_side_a(d["m_post_toss_any"], d["A"], d["team1"])
        return d.assign(day=odi.to_side_a(d["m_h24"], d["A"], d["team1"]), close=d["match_id"].map(b["p_close_A"]).fillna(pd.Series(late, index=d.index)))
    from models.ipl.market import walkforward_score as ws
    q = ws.with_captured(d, pd.read_csv(ws.PRICES))
    mid = lambda state: q[[c for c in q if c.endswith(f"_{state}")]].median(axis=1)
    return d.assign(day=mid("pre_news").to_numpy(), close=mid("post_toss").to_numpy())      # pre_news: four hours before the start


# %% scores
def loss(p, y):
    return -(np.asarray(y) * np.log(np.clip(p, 1e-6, 1)) + (1 - np.asarray(y)) * np.log(np.clip(1 - np.asarray(p), 1e-6, 1)))


def against(a, b):
    r = scoring.paired_bootstrap(np.asarray(a, float), np.asarray(b, float))
    return {k: float(r[k]) for k in ("diff", "lo", "hi")}


def scored(d):
    """Each way's loss on the winners, known minus guessed, and both against the prices."""
    from models.intl.market.betbetter import market_weight
    d = d[d["y"].notna()]
    y = d["y"].to_numpy(float)
    cols = [c for c in ("guessed", "known", "known_toss", "guessed_published", "known_published", "known_toss_published", "elo") if c in d]
    L = {c: loss(d[c].to_numpy(float), y) for c in cols}
    move = (d["known"] - d["guessed"]).abs()
    r = {"matches": len(d), "right_of_a_side": float(d["right"].mean() / 2), "mean_move": float(move.mean()), "moved_five_points": float((move >= 0.05).mean()),
         "loss": {k: float(v.mean()) for k, v in L.items()}, "coin": float(np.log(2)), "known_minus_guessed": against(L["known"], L["guessed"])}
    if "known_published" in L:
        r["known_minus_guessed_published"] = against(L["known_published"], L["guessed_published"])
    dec = y != 0.5
    r["slope"] = {w: [float(v[0]) for v in (lambda s: (s["coef"], s["se"]))(scoring.stack([d[w].to_numpy()[dec]], y[dec], d["fold"].to_numpy()[dec]))] for w in WAYS}
    # the weight that the results give the guessed price, and the step from it to the known one: 1 and 1 if both are to be taken at their word
    g, k = (scoring.logit(d[w].to_numpy()[dec]) for w in WAYS)
    b = scoring.stack([d["guessed"].to_numpy()[dec], 1 / (1 + np.exp(g - k))], y[dec], d["fold"].to_numpy()[dec])
    r["step"] = {n: [float(c), float(e)] for n, c, e in zip(("guessed", "known_from_guessed"), b["coef"], b["se"])}
    most = d["right"] <= d["right"].median()
    r["by_names"] = {name: {"matches": int(k.sum()), "right_of_a_side": float(d["right"][k].mean() / 2), **against(L["known"][k], L["guessed"][k])}
                     for name, k in (("half worst guessed", most.to_numpy()), ("rest", ~most.to_numpy()))}
    for state in ("day", "close"):
        if state in d and (k := d[state].notna().to_numpy()).sum() >= 10:
            m = loss(d[state].to_numpy(float)[k], y[k])
            r[f"price_{state}"] = {"matches": int(k.sum()), "price": float(m.mean()), "loss": {c: float(v[k].mean()) for c, v in L.items()},
                                   "minus_price": {c: against(v[k], m) for c, v in L.items()},
                                   "known_minus_guessed": against(L["known"][k], L["guessed"][k]),
                                   "weight_beside_price": {c: {a: float(b) for a, b in market_weight(d[c][k], d[state][k], y[k]).items()} for c in cols}}
    return r


def score(out=OUT):
    out.mkdir(parents=True, exist_ok=True)
    res = {}
    for key in ("test", "odi", "ipl"):
        d = ipl() if key == "ipl" else intl(key)
        q = priced(key, d)
        d.to_csv(out / f"{key}.csv", index=False, float_format="%.5f")
        res[key] = scored(q)
        if key == "test":
            res[key]["three_way"] = {"matches": len(d), **{w: float(d[f"{w}_three"].mean()) for w in WAYS}, "known_minus_guessed": against(d["known_three"], d["guessed_three"])}
        if key == "odi":
            res["odi_full_members"] = scored(q[q["full"]])
    (out / "scores.json").write_text(json.dumps(res, indent=1) + "\n")
    return res


# %% run
def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("what", choices=["sim", "score"]), a.add_argument("rest", nargs="*"), a.add_argument("--procs", type=int, default=3), a.add_argument("--force", action="store_true")
    a = a.parse_args(argv)
    if a.what == "score":
        return print(json.dumps(score(), indent=1))
    key, some = a.rest[0], a.rest[1:]
    if key != "ipl":
        return simulated(key, some or confirm.ORDER, a.procs, a.force)
    from models.ipl import walkforward as wf
    with wf.design("_t20"):
        for y in map(int, some or SEASONS):
            old = pd.read_parquet(wf.PROC / f"process_{y}_t20.parquet", columns=["sims"])
            wf.forecast_season(y, n=int(old["sims"].iloc[0]), suffix="_t20_xi", states=("known_xi",))


if __name__ == "__main__":
    main()
