"""Per-match simulator options for every strength candidate, walk-forward, written to <variant>/strength_opts.parquet
(the table models/intl/strength/hooks.py reads).

Candidates (teamAdj in shock coordinates for the side batting; homeScale on the model's home edge):
  home            homeScale = 1 + the home term of the walk-forward residual fit (level and home only); no teamAdj
  offsets         level + team batting and conceding offsets + home scale, from the walk-forward residual fit
  offsets_nohome  as offsets without the home term (homeScale 1)
  blend           the in-simulator price blend: teamAdj along the runs-per-wicket direction U, sized so the
                  simulator's two-way log-odds move from the model's to the stacked target
                  a * model + b * Elo (a, b fitted on decided matches of earlier folds; the first fold, with no
                  earlier fold, takes Elo alone, a = 0, b = 1). Uses the sensitivity run (hooks.deriv) to turn a
                  log-odds gap into a shift.
  shrink          the model's gap between the sides scaled by the lead slope of earlier folds
  elolevel0       level from results only: the sides' gap set to the margin rating's
  blend2          the blend after one secant step on the first blend run's achieved log-odds
  elolevel        level from results: the sides' gap in log runs per wicket set to the margin rating's (tuned before
                  2022-07), the XI on the day kept by the model's own gap relative to the side's usual one
"""
# %% imports
import numpy as np
import pandas as pd

from models.intl import config
from models.intl.backtest import elo, folds, scoring, simulate
from models.intl.strength import data, hooks, offsets as O
from models.intl.strength import ratings as RT

SETTINGS = dict(half_life=180.0, alpha=1.0, prior=1.0)   # chosen leave one fold out (the same in every fold)


def match_dates():
    m = pd.read_parquet(folds.LIVE / "test" / "matches.parquet", columns=["match_id", "date", "last_date"])
    m["match_id"] = m["match_id"].astype(str)
    return m


def facts(variant, sim="base"):
    """The held-out matches as the harness simulates them (A home side), with the base forecast and Elo."""
    d = simulate.load_sims(variant, sim)
    el = elo.load()
    el["match_id"] = el["match_id"].astype(str)
    return d.merge(el[["match_id", "elo_A"]], on="match_id")


# %% residual candidates
def residual_rows(variant, d, settings=SETTINGS):
    held, ins, m = data.held_out(variant), data.in_sample(variant, 24), match_dates()
    rows = []
    for cand, kw in (("home", dict(team=False, level=True, home=True)), ("offsets", {}), ("offsets_nohome", dict(home=False))):
        th, teams = O.walk(held, ins, m, settings["half_life"], settings["alpha"], settings["prior"], **kw)
        for r in d.itertuples():
            t = th[r.match_id]
            a = O.team_adj(t, teams, r.A, r.B) if cand != "home" else np.zeros(2)
            b = O.team_adj(t, teams, r.B, r.A) if cand != "home" else np.zeros(2)
            rows.append(dict(cand=cand, match_id=r.match_id, tA_s=a[0], tA_w=a[1], tB_s=b[0], tB_w=b[1],
                             homeScale=1.0 + t[2] if kw.get("home", True) else 1.0))
    return rows


# %% blend candidate
def sensitivity(variant, base="s7f_shk", step="s7f_dx_shk"):
    """Per match d(two-way log-odds)/d(log runs-per-wicket gap) from the sensitivity run; pooled median where
    a match's own estimate is unusable (near-certain forecasts)."""
    a, b = simulate.load_sims(variant, base), simulate.load_sims(variant, step)
    x = a[["match_id", "p_A", "p_B"]].merge(b[["match_id", "p_A", "p_B"]], on="match_id", suffixes=("", "_d"))
    k = (scoring.logit(scoring.two_way(x["p_A_d"], x["p_B_d"])) - scoring.logit(scoring.two_way(x["p_A"], x["p_B"]))) / hooks.DX
    med = float(np.nanmedian(k))
    k = np.where(np.isfinite(k) & (k > 0.25 * med), k, med)
    return pd.Series(k, index=x["match_id"]), med


def blend_weights(d):
    """(a, b) per fold: logistic stack of model and Elo log-odds on decided matches of earlier folds."""
    out = {}
    for i, f in enumerate(folds.FOLDS):
        prev = d["fold"].isin(folds.FOLDS[:i]) & d["res"].isin(["A", "B"])
        if not prev.any():
            out[f] = (0.0, 1.0)
            continue
        y = (d.loc[prev, "res"] == "A").astype(float)
        X = np.column_stack([scoring.logit(scoring.two_way(d.loc[prev, "p_A"], d.loc[prev, "p_B"])), scoring.logit(d.loc[prev, "elo_A"])])
        out[f] = tuple(scoring.logistic(X, y))
    return out


def blend_rows(variant, d, k):
    w = blend_weights(d)
    rows = []
    for r in d.itertuples():
        a, b = w[r.fold]
        lm = scoring.logit(scoring.two_way([r.p_A], [r.p_B]))[0]
        tgt = a * lm + b * scoring.logit([r.elo_A])[0]
        x = (tgt - lm) / k[r.match_id]
        rows.append(dict(cand="blend", match_id=r.match_id, tA_s=x / 2 * hooks.U[0], tA_w=x / 2 * hooks.U[1],
                         tB_s=-x / 2 * hooks.U[0], tB_w=-x / 2 * hooks.U[1], homeScale=1.0, target=tgt, w_model=a, w_elo=b))
    return rows


def refine_rows(variant, d, rows, first="s7f_blend_shk", base="s7f_shk", cand="blend2", cap=1.0):
    """One secant step on the blend: with the first run's achieved log-odds, rescale each match's shift so the
    simulator lands on the target (ratio kept in [0.5, 2], shift capped at |x| <= cap log runs per wicket)."""
    a, b = simulate.load_sims(variant, base).set_index("match_id"), simulate.load_sims(variant, first).set_index("match_id")
    la = pd.Series(scoring.logit(scoring.two_way(a["p_A"], a["p_B"])), index=a.index)
    lb = pd.Series(scoring.logit(scoring.two_way(b["p_A"], b["p_B"])), index=b.index)
    out = []
    for r in rows:
        if r["cand"] != "blend":
            continue
        m = r["match_id"]
        x1 = r["tA_s"] * 2 / hooks.U[0]
        want, got = r["target"] - la[m], lb[m] - la[m]
        ratio = want / got if abs(got) > 0.05 and want * got > 0 else 1.0
        x = float(np.clip(x1 * np.clip(ratio, 0.5, 2.0), -cap, cap))
        out.append(dict(r, cand=cand, tA_s=x / 2 * hooks.U[0], tA_w=x / 2 * hooks.U[1], tB_s=-x / 2 * hooks.U[0], tB_w=-x / 2 * hooks.U[1]))
    return out


# %% level from results
def usual_gap(d, gap, i, now, last, ridge=1.0):
    """The model's usual gap for match i's two sides: a ridge fit gap = L_A - L_B + h * home on the model gaps of
    held-out matches that finished before match i started (None when either side has no such match)."""
    k = (last < now)
    if not k.any():
        return None
    teams = sorted(set(d.loc[k, "A"]) | set(d.loc[k, "B"]))
    if d["A"].iloc[i] not in teams or d["B"].iloc[i] not in teams:
        return None
    ti = {t: j for j, t in enumerate(teams)}
    X = np.zeros((int(k.sum()), len(teams) + 1))
    rows = np.flatnonzero(k)
    for n, j in enumerate(rows):
        X[n, ti[d["A"].iloc[j]]] += 1
        X[n, ti[d["B"].iloc[j]]] -= 1
        X[n, -1] = float(d["home"].iloc[j] == "A")
    b = np.linalg.solve(X.T @ X + ridge * np.eye(X.shape[1]), X.T @ gap[rows])
    return b[ti[d["A"].iloc[i]]] - b[ti[d["B"].iloc[i]]] + b[-1] * float(d["home"].iloc[i] == "A")


def elolevel_rows(variant, d, xi=True):
    """Target gap in log runs per wicket = margin rating gap (with its home edge, tuned before 2022-07) plus, with
    xi, the XI deviation: the model's gap (log ratio of expected first-innings totals) minus its usual gap for the
    two sides. Shift x = target - model gap, split between the sides along U."""
    m, _ = RT.build()
    m["match_id"] = m["match_id"].astype(str)
    dd = m.set_index("match_id")["d"]
    gap = np.log(d["x_t1A"].to_numpy()) - np.log(d["x_t1B"].to_numpy())
    last = match_dates().set_index("match_id")["last_date"].reindex(d["match_id"]).to_numpy()
    rows = []
    for i, r in enumerate(d.itertuples()):
        u = usual_gap(d, gap, i, np.datetime64(r.date), last) if xi else None
        dev = 0.0 if u is None else gap[i] - u
        x = dd[r.match_id] + dev - gap[i]
        rows.append(dict(cand="elolevel" if xi else "elolevel0", match_id=r.match_id, tA_s=x / 2 * hooks.U[0], tA_w=x / 2 * hooks.U[1],
                         tB_s=-x / 2 * hooks.U[0], tB_w=-x / 2 * hooks.U[1], homeScale=1.0, xi_dev=dev, cold=u is None))
    return rows


# %% shrink the model's gaps
def shrink_rows(variant, d):
    """The model's gap between the sides (log ratio of expected first-innings totals) times c, c the slope of the
    actual first-innings lead on the expected lead over decided and drawn matches of earlier folds (1 in the first
    fold, which has none). Shift x = (c - 1) * gap."""
    gap = np.log(d["x_t1A"].to_numpy()) - np.log(d["x_t1B"].to_numpy())
    xl, lead = (d["x_t1A"] - d["x_t1B"]).to_numpy(), (d["t1A"] - d["t1B"]).to_numpy()
    rows = []
    for i, f in enumerate(folds.FOLDS):
        prev = d["fold"].isin(folds.FOLDS[:i]).to_numpy() & np.isfinite(lead)
        c = float(np.polyfit(xl[prev], lead[prev], 1)[0]) if prev.sum() > 10 else 1.0
        c = min(max(c, 0.0), 1.0)
        for j in np.flatnonzero((d["fold"] == f).to_numpy()):
            x = (c - 1) * gap[j]
            rows.append(dict(cand="shrink", match_id=d["match_id"].iloc[j], tA_s=x / 2 * hooks.U[0], tA_w=x / 2 * hooks.U[1],
                             tB_s=-x / 2 * hooks.U[0], tB_w=-x / 2 * hooks.U[1], homeScale=1.0, c=c))
    return rows


# %% write
def build(variant, prefix="s7f"):
    """prefix names the simulator runs the sim-based candidates lean on: <prefix>_shk (reference with held-out
    shocks), <prefix>_dx_shk (sensitivity run), <prefix>_blend_shk (first blend run, for blend2)."""
    base_sim, step_sim = f"{prefix}_shk", f"{prefix}_dx_shk"
    d = facts(variant, base_sim)
    rows = residual_rows(variant, d) + shrink_rows(variant, d)
    try:
        k, med = sensitivity(variant, base_sim, step_sim)
        rows += blend_rows(variant, d, k)
        try:
            rows += refine_rows(variant, d, rows, first=f"{prefix}_blend_shk", base=base_sim)
        except FileNotFoundError:
            pass
        rows += elolevel_rows(variant, d) + elolevel_rows(variant, d, xi=False)
    except FileNotFoundError:
        print("no sensitivity run yet: blend and elolevel skipped", flush=True)
    t = pd.DataFrame(rows)
    p = hooks.opts_path(variant)
    tmp = p.with_suffix(".tmp")
    t.to_parquet(tmp, index=False)
    tmp.replace(p)
    print(f"{p}: {t.groupby('cand').size().to_dict()}", flush=True)
    return t
