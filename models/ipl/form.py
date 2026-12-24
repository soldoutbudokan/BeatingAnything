"""What a season's ratings have missed so far, put back before each match.

A fold's ratings stand still from the season's first match. This layer prices every IPL delivery played since with the
simulator's own parameters, and learns from the misses (runs scored minus runs expected) three corrections, each shrunk:

  groups    men whose T20 record is thin or comes from other leagues, from the held-out deliveries of the seasons before.
            Cricsheet has few Syed Mushtaq Ali Trophy matches from 2022 to 2025, so many a "newcomer" is not one.
  batters   a man's own miss since the season began.
  level     the season's scoring since it began: both sides alike, so it moves totals and not who wins.

Nothing in a correction postdates the match it is used for. All three move a rating along the direction in which scoring
rises from season to season (the match shock's), in runs a delivery.

    python -m models.ipl.form 2023 2024 2025 2026        (data/processed/ipl/wf_miss_<year>.parquet, the misses)
"""
# %% imports
import copy
import functools
import json
import sys

import numpy as np
import pandas as pd

from models.ipl.config import CLASSES, PROC, TIERS
from models.ipl.sim import Params

C = {c: i for i, c in enumerate(CLASSES)}
FIRST = 2015                    # the first season with held-out deliveries
GROUPS = ("indian_lt60", "indian_60_199", "overseas_lt200", "smat_share", "other_league_share")
GROUP_SD = 15.0 / 120.0         # prior spread of a group's miss, runs a delivery (15 runs over 120 deliveries)
BAT_PRIOR = 240.0               # deliveries at zero miss counted beside a batter's own
LEVEL_PRIOR = 2000.0            # the same for the season's level: about eight matches
BALL_VAR = 2.7                  # variance of the runs off one delivery


# %% pricing deliveries as the simulator would
def expected_runs(P, b, ex):
    """Runs (extras included) the simulator expects off each delivery of b, from its parameter file and state rules. A man the
    file does not know gets the simulator's prior, as he would in a forecast. ex: mean runs of a wide, no-ball, bye, run out."""
    env = P.raw["default_env"]
    inn, ph = b["innings"].to_numpy(int), b["phase"].to_numpy(int)
    ov, wk, bf = b["over"].to_numpy(int), np.minimum(b["wkts_before"].to_numpy(int), 7), b["bf_before"].to_numpy(int)
    z = P.base[inn - 1, ov, wk] + P.bf[ph, np.searchsorted(P.bf_edges, bf, side="right") - 1]
    eph = P.env_phase.get(env)
    z = z + P.env[env] + (0 if eph is None else eph[inn - 1, ph] if eph.ndim == 3 else eph[ph])
    left = np.maximum(120 - b["legal_before"].to_numpy(int), 1)
    rate = (b["target"].to_numpy(float) - b["score_before"].to_numpy(float)) * 6.0 / left
    chase = (inn == 2) & np.isfinite(rate)
    rb = np.clip(np.searchsorted(P.rrr_edges, np.where(chase, rate, 0.0), side="right"), 0, 7)
    z[chase] += P.chase[ph[chase], rb[chase]]
    if P.chase_hi is not None:
        hb = np.where(rate >= 24, 1, np.where(rate >= 20, 0, -1))
        k = chase & (hb >= 0)
        z[k] += P.chase_hi[ph[k], hb[k]]
    if P.chase_w is not None:
        wih = 10 - b["wkts_before"].to_numpy(int)
        wb3 = np.select([wih <= 3, wih <= 6], [0, 1], 2)
        z[chase] += P.chase_w[ph[chase], rb[chase], wb3[chase]]
    # the men and the ground, one lookup per name
    bi, bats = pd.factorize(b["batter"])
    wi, bowls = pd.factorize(b["bowler"])
    vi, venues = pd.factorize(b["venue"].astype(str))
    B, W = [P.batter(p) for p in bats], [P.bowler(p) for p in bowls]
    V = [P.raw["venues"].get(v) or P.raw["venue_neutral"] for v in venues]
    arr = lambda rows, key: np.array([r[key] for r in rows], float)
    spin, left_h = np.array([bool(w.get("spin")) for w in W])[wi], np.array([a.get("hand") == "L" for a in B])[bi]
    on = lambda k: np.asarray(k, float)[:, None]
    z += arr(V, "base")[vi] + on(inn == 2) * arr(V, "i2")[vi] + on(spin) * arr(V, "spin")[vi]
    z += arr(B, "b")[bi] + on(ph == 0) * arr(B, "pp")[bi] + on(ph == 2) * arr(B, "de")[bi] + on(spin) * arr(B, "sp")[bi]
    z += on(bf < P.early_bf) * arr(B, "ea")[bi]
    z += arr(W, "b")[wi] + on(ph == 0) * arr(W, "pp")[wi] + on(ph == 2) * arr(W, "de")[wi] + on(left_h) * arr(W, "lh")[wi]
    subs = [w["sub"] for w in W]
    z += np.array([P.sub[s] for s in subs])[wi] + on(left_h) * np.array([P.sub_lhb[s] for s in subs])[wi]
    z += np.array([P.sub_phase[s] for s in subs])[wi, ph]
    split = {(i, s): v for i, a in enumerate(B) for s, v in (a.get("ty") or {}).items()}
    if split:
        key = pd.MultiIndex.from_arrays([bi, np.array(subs, object)[wi]])
        at = pd.MultiIndex.from_tuples(split).get_indexer(key)
        z[at >= 0] += np.array(list(split.values()), float)[at[at >= 0]]
    e = np.exp(z - z.max(axis=1, keepdims=True))
    return runs_of(e / e.sum(axis=1, keepdims=True), ex)


def runs_of(p, ex):
    """Runs, extras included, expected off deliveries whose outcomes have the chances p. ex: as for expected_runs."""
    return (p[:, C["r1"]] + 2 * p[:, C["r2"]] + 3 * p[:, C["r3"]] + 4 * p[:, C["r4"]] + 6 * p[:, C["r6"]] + p[:, C["wide"]] * ex["wide_mean"]
            + p[:, C["noball"]] * (1 + ex["nb_bat_mean"]) + p[:, C["runout"]] * ex["ro_runs_mean"] + p[:, C["byes"]] * ex["bye_mean"])


@functools.lru_cache(maxsize=1)
def countries():
    from models.ipl.team import nationality
    return nationality(pd.read_parquet(PROC / "matches.parquet"))[0]


def group_rows(ids, cov, who, nat=None):
    """GROUPS as columns for each man, from his record at the fold's cut-off (cov). who: "bat" or "bowl". nat: each man's
    country; one whose country is not known is taken for an uncapped Indian."""
    c = cov.reindex(ids)
    n = c["career_balls_faced" if who == "bat" else "career_balls_bowled"].fillna(0).to_numpy(float)
    away = (countries() if nat is None else nat).reindex(ids).fillna("India").ne("India").to_numpy()
    t = {k: c[f"{who}_tier_{k}"].fillna(0).to_numpy(float) for k in TIERS}
    known = n >= 200
    return np.column_stack([(n < 60) & ~away, (n >= 60) & ~known & ~away, ~known & away, known * t["india_dom"],
                            known * (t["top_fr"] + t["dom"])]).astype(float)


def full_length():
    f = pd.read_parquet(PROC / "frame.parquet")
    return f[~f["reduced"]].reset_index(drop=True)


def misses(year, f=None, force=False):
    """The season's IPL deliveries with the runs the fold's simulator parameters expected off each, kept as
    wf_miss_<year>.parquet. Every reduced match is left out, as in the forecasts. The design with sized priors prices them with its fit
    (holdout.forecast): there the simulator's rates are those given the swings it draws, not a delivery's average."""
    from models.ipl import walkforward as wf
    from models.ipl.ratings import extras_dists
    path = PROC / f"wf_miss{wf.DESIGN}_{year}.parquet"
    if path.exists() and not force and path.stat().st_mtime > wf.params_path(year).stat().st_mtime:
        return pd.read_parquet(path)
    f = full_length() if f is None else f
    cut = wf.cutoff(wf.ipl_matches(), year)
    _, ex = extras_dists(f[f["date"] < cut], since=f"{year - wf.EXTRAS_SEASONS}-01-01")
    b = f[(f["comp"].astype(str) == "IPL") & (f["date"].dt.year == year)].reset_index(drop=True)
    d = b[["match_id", "date", "innings", "phase", "batter", "bowler", "runs_total"]].copy()
    d["match_id"] = d["match_id"].astype(str)
    if wf.DESIGN:
        from models.ipl.holdout import forecast
        d["x"] = runs_of(forecast(wf.model_path(year), b, pd.read_parquet(wf.cov_path(year))), ex)
    else:
        d["x"] = expected_runs(Params.load(wf.params_path(year)), b, ex)
    d["year"] = year
    d.to_parquet(path, index=False)
    return d


# %% the corrections
def group_offsets(seasons, covs, sd=GROUP_SD):
    """{"bat": GROUPS' misses a delivery, "bowl": the same}: ridge estimates from whole seasons (misses' tables), each season,
    innings and phase centred on its own mean. covs: {year: the fold's covariates}. Zeros without a season to learn from."""
    if not seasons:
        return {"bat": np.zeros(len(GROUPS)), "bowl": np.zeros(len(GROUPS))}
    X, y = [], []
    for d in seasons:
        r = (d["runs_total"] - d["x"]).astype(float)
        y.append((r - r.groupby([d["innings"], d["phase"]]).transform("mean")).to_numpy())
        cols = []
        for who, col in (("bat", "batter"), ("bowl", "bowler")):
            i, ids = pd.factorize(d[col])
            cols.append(group_rows(ids, covs[int(d["year"].iloc[0])], who)[i])
        X.append(np.hstack(cols))
    X, y = np.vstack(X), np.concatenate(y)
    X = X - X.mean(0)
    g = np.linalg.solve(X.T @ X / BALL_VAR + np.eye(X.shape[1]) / sd ** 2, X.T @ y / BALL_VAR)
    return {"bat": g[:len(GROUPS)], "bowl": g[len(GROUPS):]}


class Form:
    """The corrections for one season: Form(year).before(date) gives those known on the morning of `date`."""

    def __init__(self, year, d, cov, offsets, bat_prior=BAT_PRIOR, level_prior=LEVEL_PRIOR):
        self.year, self.g, self.bat_prior, self.level_prior = year, offsets, bat_prior, level_prior
        # every man of the fold's covariates; one the fold does not know counts as an Indian without a delivery
        self.by_group = {w: dict(zip(cov.index, group_rows(cov.index, cov, w) @ offsets[w])) for w in ("bat", "bowl")}
        self.unknown = {w: float(offsets[w][0]) for w in ("bat", "bowl")}
        d = d.sort_values("date", kind="stable")
        self.day = d["date"].to_numpy("datetime64[D]")
        self.batter, self.cell = d["batter"].to_numpy(), (d["innings"].to_numpy(int) - 1) * 3 + d["phase"].to_numpy(int)
        self.r = (d["runs_total"] - d["x"]).to_numpy(float) - self.group("bat", d["batter"]) - self.group("bowl", d["bowler"])

    def group(self, who, ids):
        t, z = self.by_group[who], self.unknown[who]
        return np.array([t.get(i, z) for i in ids], float)

    def before(self, date):
        """(function giving a batter's correction, the same for a bowler, the level): runs a delivery."""
        n = int(np.searchsorted(self.day, np.datetime64(pd.Timestamp(date), "D")))         # deliveries on earlier days
        r, level, own = self.r[:n], 0.0, {}
        if n:
            level = float(r.sum() / (n + self.level_prior))
            m = np.bincount(self.cell[:n], r, 6) / np.maximum(np.bincount(self.cell[:n], minlength=6), 1)
            e = r - m[self.cell[:n]]                                            # the season's own level is nobody's form
            i, u = pd.factorize(self.batter[:n])
            own = dict(zip(u, np.bincount(i, e) / (np.bincount(i) + self.bat_prior)))
        bat, bowl = self.by_group["bat"], self.by_group["bowl"]
        return (lambda p: bat.get(p, self.unknown["bat"]) + own.get(p, 0.0), lambda p: bowl.get(p, self.unknown["bowl"]), level)


def load(year, **kw):
    """Form for a walk-forward season: its own deliveries so far, and group misses from the seasons before it."""
    from models.ipl.walkforward import cov_path
    cov = lambda y: pd.read_parquet(cov_path(y))
    past = [y for y in range(FIRST, year)]
    return Form(year, misses(year), cov(year), group_offsets([misses(y) for y in past], {y: cov(y) for y in past}), **kw)


def applied(year, F=None):
    """The season's deliveries (misses) with the correction each batter (`groups_bat`, `own`) and bowler (`groups_bowl`) and the
    season (`level`) had on the morning of the match: what the corrections said against what happened."""
    F = load(year) if F is None else F
    out = []
    for day, g in misses(year).groupby("date"):
        bat, _, level = F.before(day)
        gb, gw = F.group("bat", g["batter"]), F.group("bowl", g["bowler"])
        out.append(g.assign(groups_bat=gb, groups_bowl=gw, own=np.array([bat(p) for p in g["batter"]]) - gb, level=level))
    return pd.concat(out, ignore_index=True)


# %% ratings with the corrections on
class Adjusted(Params):
    """Simulator parameters with a batter's, a bowler's and the season's correction added along the scoring direction. unit:
    runs a delivery per unit of that direction."""

    def __init__(self, P, bat, bowl, level, unit):
        self.__dict__.update(copy.copy(P.__dict__))
        self._bat, self._bowl = bat, bowl
        self._way = np.asarray(P.shock_dir, float) / unit
        env = P.raw["default_env"]
        self.env = {**P.env, env: P.env[env] + level * self._way}

    def batter(self, pid):
        a = super().batter(pid)
        return {**a, "b": np.asarray(a["b"], float) + self._bat(pid) * self._way}

    def bowler(self, pid):
        w = super().bowler(pid)
        return {**w, "b": np.asarray(w["b"], float) + self._bowl(pid) * self._way}


def unit_of(year):
    from models.ipl.walkforward import info_path
    return float(json.loads(info_path(year).read_text())["shock_runs_per_unit"])


# %% run
if __name__ == "__main__":
    f = full_length()
    for y in map(int, sys.argv[1:]):
        d = misses(y, f)
        print(y, len(d), "deliveries,", d["match_id"].nunique(), "matches", flush=True)
