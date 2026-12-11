"""Why does a results-only Elo rank Test sides better than the ball model? Tests of the declared hypotheses on the
walk-forward folds (held-out residuals and simulations of a variant; no refits).

  (a) thin records: summed player ratings carry noise a team rating averages away
  (b) home edge too large
  (c) team-level strength persists beyond what the players carry
  (d) results carry information beyond run margins

    python -m models.intl.strength diag VARIANT
"""
# %% imports
import pickle

import numpy as np
import pandas as pd

from models.intl.backtest import elo, folds, scoring, simulate
from models.intl.strength import data, offsets as O
from models.intl.strength import ratings as RT

THIN = 1500   # career balls (faced or bowled) before the cut-off below which a record counts as thin


# %% side residuals in log runs per wicket
def side_resid(inn, S=None):
    """Per (match, batting side): GLS shock estimate z (scoring, wicket) of the side's innings and its projection on
    log runs per wicket (lrpw) with standard error."""
    g = data.side_table(inn.assign(h_r=inn["h_r"], h_w=inn["h_w"]))
    G, Om, r, _ = O.arrays(g, S)
    Oi = np.linalg.inv(Om)
    A = np.einsum("nji,njk,nkl->nil", G, Oi, G)
    C = np.linalg.inv(A)
    z = np.einsum("nij,njk,nkl,nl->ni", C, G.transpose(0, 2, 1), Oi, r)
    u = np.array([0.934, -0.969])   # d log runs-per-wicket / d (scoring, wicket) shift (pooled held-out gradients)
    g["z_s"], g["z_w"] = z[:, 0], z[:, 1]
    g["lrpw"] = z @ u
    g["se"] = np.sqrt(np.einsum("i,nij,j->n", u, C, u))
    return g


# %% (a) thin records
def thin_share(variant, held_balls=None):
    """Per held-out innings: share of balls faced by thin-record batters and bowled by thin-record bowlers."""
    out = []
    for f in folds.FOLDS:
        d = folds.fold_dir(variant, f)
        with open(d / "ratings.pkl", "rb") as fh:
            rt = pickle.load(fh)
        nb, nw = rt["BAT_cov"]["balls"], rt["BOWL_cov"]["balls"]
        b = pd.read_parquet(d / "resid.parquet", columns=["match_id", "inn", "batter", "bowler"])
        b["tb"] = b["batter"].astype(str).map(nb).fillna(0).lt(THIN)
        b["tw"] = b["bowler"].astype(str).map(nw).fillna(0).lt(THIN)
        x = b.groupby(["match_id", "inn"], observed=True)[["tb", "tw"]].mean().reset_index()
        x["match_id"] = x["match_id"].astype(str)
        out.append(x)
    return pd.concat(out, ignore_index=True)


def wls(y, X, w, groups=None):
    """Weighted least squares with match-clustered standard errors. Returns (coef, se)."""
    X = np.column_stack([np.ones(len(y)), X])
    W = X * w[:, None]
    A = np.linalg.inv(X.T @ W)
    b = A @ (W.T @ y)
    e = (y - X @ b)[:, None] * W
    if groups is not None:
        e = pd.DataFrame(e).groupby(np.asarray(groups)).sum().to_numpy()
    return b, np.sqrt(np.diag(A @ (e.T @ e) @ A))


def test_thin(variant):
    """Bias and noise of side residuals against the side's thin-record share (batting and the opposing attack)."""
    inn = data.held_out(variant)
    th = thin_share(variant)
    s = side_resid(inn)
    t = inn.merge(th, on=["match_id", "inn"])
    t = t.groupby(["match_id", "bat"])[["tb", "tw"]].mean().reset_index()
    s = s.merge(t, on=["match_id", "bat"])
    w = 1 / s["se"] ** 2
    zz = (s["lrpw"] / s["se"]) ** 2   # standardised squared residual: 1 on average if the noise is as modelled
    X = s[["tb", "tw"]].to_numpy()
    rows = []
    for name, y, ww in (("bias: lrpw residual", s["lrpw"].to_numpy(), w.to_numpy()), ("noise: squared z", zz.to_numpy(), np.ones(len(s)))):
        b, se = wls(y, X, ww, s["match_id"])
        rows.append(dict(test=name, const=b[0], thin_bat=b[1], se_bat=se[1], thin_bowl=b[2], se_bowl=se[2]))
    out = pd.DataFrame(rows)
    out.attrs["share"] = s[["tb", "tw"]].describe().loc[["mean", "25%", "75%"]]
    return out, s


# %% (c) persistence of side residuals by gap
def persistence(variant, gaps=(0, 60, 180, 365, 2000)):
    """Pairs of held-out side residuals of the same team in the same role (batting; conceding), the later one priced
    by a model fitted after the earlier one was played when they sit in different folds. Precision-weighted
    correlation by gap in days."""
    s = side_resid(data.held_out(variant))
    rows = []
    for role, key in (("batting", "bat"), ("conceding", "bowl")):
        x = s[["match_id", "date", key, "lrpw", "se", "fold"]].rename(columns={key: "team"})
        p = x.merge(x, on="team", suffixes=("_i", "_j"))
        p = p[p["date_j"] > p["date_i"]]
        p["gap"] = (p["date_j"] - p["date_i"]).dt.days
        for lo, hi in zip(gaps[:-1], gaps[1:]):
            q = p[(p["gap"] > lo) & (p["gap"] <= hi)]
            w = 1 / (q["se_i"] ** 2 * q["se_j"] ** 2)
            # slope of the later residual on the earlier one, precision weighted, clustered by the later match
            b, se = wls(q["lrpw_j"].to_numpy(), q["lrpw_i"].to_numpy()[:, None], (1 / q["se_j"] ** 2).to_numpy(), q["match_id_j"])
            rows.append(dict(role=role, gap=f"{lo + 1}-{hi} days", pairs=len(q), same_fold=float((q["fold_i"] == q["fold_j"]).mean()),
                             slope=b[1], se=se[1]))
    return pd.DataFrame(rows)


# %% (d) margins against results
def margin_vs_win():
    """Held-out two-way log loss of the margin Elo and a hybrid (tuned before 2022-07) against the win/loss Elo."""
    el = elo.load()
    el["match_id"] = el["match_id"].astype(str)
    k = el["result"].eq("win") & (el["date"] >= folds.cut_of(folds.FOLDS[0]))
    y = el.loc[k, "sA"].to_numpy()
    base = scoring.ll2_each(el.loc[k, "elo_A"], y)
    rows = [dict(rating="win/loss Elo (harness)", tuned_ll=np.nan, held_ll=base.mean(), vs_elo="")]
    for name, mix in (("margin Elo", (1.0,)), ("hybrid (margin and result)", (0.25, 0.5, 0.75))):
        m, t = RT.build(mix)
        m["match_id"] = m["match_id"].astype(str)
        p = m.set_index("match_id").loc[el.loc[k, "match_id"], "p"].to_numpy()
        b = scoring.paired_bootstrap(scoring.ll2_each(p, y), base)
        rows.append(dict(rating=name, tuned_ll=t["ll"], held_ll=scoring.ll2(p, y), vs_elo=f"{b['diff']:+.3f} [{b['lo']:+.3f}, {b['hi']:+.3f}]",
                         K=t["K"], H=t["H"], b=t["b"], mix=t["mix"]))
    return pd.DataFrame(rows)


# %% team view: model against Elo
def team_view(variant, sim="base"):
    """Per team: matches, wins, the model's (LOFO-scaled) and Elo's expected wins on decided matches, mean
    disagreement (Elo log-odds minus scaled model log-odds, from the team's side) and mean held-out side residuals."""
    d = simulate.load_sims(variant, sim)
    el = elo.load()
    el["match_id"] = el["match_id"].astype(str)
    d = d.merge(el[["match_id", "elo_A"]], on="match_id")
    d = d[d["res"].isin(["A", "B"])].reset_index(drop=True)
    y = (d["res"] == "A").astype(float).to_numpy()
    p = scoring.two_way(d["p_A"], d["p_B"])
    _, sc = scoring.temper_lofo(p, y, d["fold"].to_numpy())
    lp = scoring.logit(p) * d["fold"].map(sc).to_numpy()
    le = scoring.logit(d["elo_A"])
    s = side_resid(data.held_out(variant))
    bat = s.groupby("bat")["lrpw"].agg(["mean", "size"])
    con = s.groupby("bowl")["lrpw"].mean()
    rows = []
    for t in sorted(set(d["A"]) | set(d["B"])):
        for side, sg in (("A", 1), ("B", -1)):
            pass
        a, b = (d["A"] == t).to_numpy(), (d["B"] == t).to_numpy()
        n = a | b
        sgn = np.where(a, 1, -1)[n]
        won = np.where(a, y, 1 - y)[n]
        pm, pe = 1 / (1 + np.exp(-sgn * lp[n])), 1 / (1 + np.exp(-sgn * le[n]))
        rows.append(dict(team=t, decided=int(n.sum()), won=won.sum(), model_exp=pm.sum(), elo_exp=pe.sum(),
                         elo_minus_model=float(np.mean(sgn * (le[n] - lp[n]))),
                         bat_resid=bat["mean"].get(t, np.nan), conc_resid=con.get(t, np.nan)))
    return pd.DataFrame(rows)


# %% (b) home scale
def home_scales(variant):
    """Home scale estimated from residuals (level and home only): all held-out innings, by fold and by year, and
    from each fold model's in-sample 24 months before its cut-off (what a walk-forward estimate starts from)."""
    held, ins = data.held_out(variant), data.in_sample(variant, 24)
    S = O.shock_cov()

    def est(g):
        G, Om, r, h = O.arrays(g, S)
        X = O.design(g, [], G, h, team=False)[:, :, :3]
        Oi = np.linalg.inv(Om)
        th, C = O.solve(X, Oi, r, np.ones(len(g)), np.diag([1e-6] * 3))
        # match-clustered standard error
        e = r - np.einsum("nip,p->ni", X, th)
        sc = pd.DataFrame(np.einsum("nji,njk,nk->ni", X, Oi, e)).groupby(g["match_id"].to_numpy()).sum().to_numpy()
        se = np.sqrt((C @ (sc.T @ sc) @ C)[2, 2])
        return 1 + th[2], se, g["match_id"].nunique()

    rows = [dict(window="held-out, all folds", **dict(zip(("scale", "se", "matches"), est(held))))]
    for f in folds.FOLDS:
        rows.append(dict(window=f"held-out {f}", **dict(zip(("scale", "se", "matches"), est(held[held["fold"] == f])))))
        rows.append(dict(window=f"in-sample 24m before {f}", **dict(zip(("scale", "se", "matches"), est(ins[ins["fold"] == f])))))
    for y, g in held.groupby(held["date"].dt.year):
        rows.append(dict(window=f"held-out {y}", **dict(zip(("scale", "se", "matches"), est(g)))))
    return pd.DataFrame(rows)


# %% the model's team level against Elo
def fold_levels(d, gap):
    """Per fold: the model's team levels L and home term h from gap = L_A - L_B + h * home over the fold's matches
    (all are forecasts made at the cut-off, so no outcome enters). Returns (fitted team part, home part)."""
    team, hp = np.zeros(len(d)), np.zeros(len(d))
    levels = []
    hm = (d["home"] == "A").to_numpy().astype(float)
    for f in folds.FOLDS:
        idx = np.flatnonzero((d["fold"] == f).to_numpy())
        teams = sorted(set(d["A"].iloc[idx]) | set(d["B"].iloc[idx]))
        ti = {t: j for j, t in enumerate(teams)}
        X = np.zeros((len(idx), len(teams) + 1))
        for n, j in enumerate(idx):
            X[n, ti[d["A"].iloc[j]]] += 1
            X[n, ti[d["B"].iloc[j]]] -= 1
            X[n, -1] = hm[j]
        b = np.linalg.lstsq(np.vstack([X, 0.01 * np.eye(X.shape[1])]), np.concatenate([gap[idx], np.zeros(X.shape[1])]), rcond=None)[0]
        b[:-1] -= b[:-1].mean()
        team[idx], hp[idx] = X[:, :-1] @ b[:-1], X[:, -1] * b[-1]
        levels += [dict(fold=f, team=t, model_level=b[ti[t]]) for t in teams]
    return team, hp, pd.DataFrame(levels)


def decompose(variant, sim="base"):
    """Split the model's gap (log ratio of expected first-innings totals) into a team-level part, a home part and the
    match's own deviation (XI, ground, day); regress the first-innings lead and the result on the parts, alone and
    beside Elo."""
    d = simulate.load_sims(variant, sim)
    el = elo.load()
    el["match_id"] = el["match_id"].astype(str)
    d = d.merge(el[["match_id", "elo_A"]], on="match_id")
    gap = np.log(d["x_t1A"].to_numpy() / d["x_t1B"].to_numpy())
    team, hp, _ = fold_levels(d, gap)
    dev = gap - team - hp
    le = scoring.logit(d["elo_A"])
    lead = (d["t1A"] - d["t1B"]).to_numpy()
    k = np.isfinite(lead)
    kk = d["res"].isin(["A", "B"]).to_numpy()
    y = (d["res"] == "A").to_numpy().astype(float)[kk]
    rows = []
    for name, cols in (("model parts", [team, hp, dev]), ("model parts + Elo", [team, hp, dev, le])):
        X = np.column_stack(cols)
        b, se = wls(lead[k], X[k], np.ones(k.sum()), d["match_id"][k])
        Xw = np.column_stack([np.ones(kk.sum()), X[kk]])
        bw = scoring.logistic(Xw, y)
        pr = 1 / (1 + np.exp(-Xw @ bw))
        sw = np.sqrt(np.diag(np.linalg.inv((Xw * (pr * (1 - pr))[:, None]).T @ Xw)))
        names = ["team", "home", "own"] + (["Elo"] if len(cols) == 4 else [])
        for j, nm in enumerate(names):
            rows.append(dict(fit=name, term=nm, sd=float(np.std(cols[j])), lead_coef=b[j + 1], lead_se=se[j + 1], win_coef=bw[j + 1], win_se=sw[j + 1]))
    return pd.DataFrame(rows)


def levels_vs_elo(variant, sim="base"):
    """Per fold: the model's team levels (log runs-per-wicket units) against Elo ratings at the cut-off: slope of
    model level on Elo (per 100 Elo points) and correlation."""
    d = simulate.load_sims(variant, sim)
    gap = np.log(d["x_t1A"].to_numpy() / d["x_t1B"].to_numpy())
    _, _, lv = fold_levels(d, gap)
    m = elo.matches()
    rows = []
    for f, g in lv.groupby("fold", sort=False):
        _, R = elo.run(m[m["last_date"] < folds.cut_of(f)], 28, 120, 0.0)
        e = g["team"].map(R).astype(float)
        e = e - e.mean()
        sl = np.polyfit(e / 100, g["model_level"], 1)[0]
        rows.append(dict(fold=f, teams=len(g), slope_per_100elo=sl, corr=float(np.corrcoef(e, g["model_level"])[0, 1])))
    return pd.DataFrame(rows), lv


def thin_terciles(variant, sim="base"):
    """Matches split by the XIs' thin-record share (thirds): lead calibration slope, the model's and Elo's two-way
    log loss (the model also rescaled within the group) and first-innings lead R2."""
    d = simulate.load_sims(variant, sim)
    el = elo.load()
    el["match_id"] = el["match_id"].astype(str)
    d = d.merge(el[["match_id", "elo_A"]], on="match_id")
    th = thin_share(variant)
    th["thin"] = (th["tb"] + th["tw"]) / 2
    d["thin"] = d["match_id"].map(th.groupby("match_id")["thin"].mean())
    q = d["thin"].quantile([1 / 3, 2 / 3]).to_numpy()
    d["grp"] = np.where(d["thin"] <= q[0], "1 established", np.where(d["thin"] <= q[1], "2 middle", "3 thin"))
    p = scoring.two_way(d["p_A"], d["p_B"])
    rows = []
    for gname, g in d.groupby("grp"):
        i = g.index.to_numpy()
        k = g["res"].isin(["A", "B"]).to_numpy()
        y = (g["res"].to_numpy()[k] == "A").astype(float)
        lead, xl = (g["t1A"] - g["t1B"]).to_numpy(), (g["x_t1A"] - g["x_t1B"]).to_numpy()
        kk = np.isfinite(lead)
        b, se = wls(lead[kk], xl[kk, None], np.ones(kk.sum()), g["match_id"].to_numpy()[kk])
        rows.append(dict(group=gname, matches=len(g), decided=int(k.sum()), thin=g["thin"].mean(), lead_slope=b[1], lead_se=se[1],
                         ll_model=scoring.ll2(p[i][k], y), ll_model_rescaled_in_group=scoring.temper(p[i][k], y)[1],
                         ll_elo=scoring.ll2(g["elo_A"].to_numpy()[k], y),
                         lead_r2_model=np.corrcoef(xl[kk], lead[kk])[0, 1] ** 2,
                         lead_r2_elo=np.corrcoef(scoring.logit(g["elo_A"].to_numpy()[kk]), lead[kk])[0, 1] ** 2))
    return pd.DataFrame(rows)
