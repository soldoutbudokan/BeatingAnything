"""Score strength candidates on the held-out Tests: the harness's measures plus the stack against Elo, AUC, the
first-innings lead regression and paired bootstraps against the baseline, Elo and the price blend.

    python -m models.intl.strength score VARIANT SIM [SIM ...] [--ref SIM]
"""
# %% imports
import numpy as np
import pandas as pd

from models.intl.backtest import elo, folds, scoring, simulate

pd.set_option("display.width", 250)
pd.set_option("display.max_columns", 40)


def auc(p, y):
    p, y = np.asarray(p, float), np.asarray(y, bool)
    r = pd.Series(p).rank().to_numpy()
    n1, n0 = y.sum(), (~y).sum()
    return float((r[y].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def frame(variant, sims):
    d = None
    for s in sims:
        x = simulate.load_sims(variant, s)
        keep = ["match_id", "p_A", "p_B", "p_draw", "x_t1A", "x_t1B", "sd_t1A", "sd_t1B"] + [c for c in x if c.startswith("q") and "_t1" in c]
        x = x.rename(columns={c: f"{s}|{c}" for c in keep if c != "match_id"})
        d = x if d is None else d.merge(x[["match_id"] + [f"{s}|{c}" for c in keep if c != "match_id"]], on="match_id")
    el = elo.load()
    el["match_id"] = el["match_id"].astype(str)
    return d.merge(el[["match_id", "elo_A"]], on="match_id").sort_values("date").reset_index(drop=True)


def blend_prob(p, e, y, fold, decided):
    """Price blend: logistic stack of model and Elo log-odds fitted on decided matches of earlier folds (the first
    fold, with none, takes Elo alone)."""
    out = np.full(len(p), np.nan)
    X = np.column_stack([scoring.logit(p), scoring.logit(e)])
    for i, f in enumerate(folds.FOLDS):
        m = fold == f
        prev = np.isin(fold, folds.FOLDS[:i]) & decided
        b = scoring.logistic(X[prev], y[prev]) if prev.any() else np.array([0.0, 1.0])
        out[m] = 1 / (1 + np.exp(-(X[m] @ b)))
    return out


# %% table
def table(variant, sims, ref=None, extra=None):
    """One row per forecaster. extra: {name: two-way probabilities over the frame's rows} added as forecasters."""
    d = frame(variant, sims)
    res = d["res"].to_numpy()
    k = np.isin(res, ["A", "B"])
    y = (res == "A").astype(float)
    g = d["fold"].to_numpy()
    e = d["elo_A"].to_numpy()
    fc = {s: scoring.two_way(d[f"{s}|p_A"], d[f"{s}|p_B"]) for s in sims}
    for s in list(sims):
        fc[f"blend({s}, Elo)"] = blend_prob(fc[s], e, y, g, k)
    fc["Elo"] = e
    fc.update(extra or {})
    ref = ref or sims[0]
    lead = (d["t1A"] - d["t1B"]).to_numpy()
    lk = np.isfinite(lead)
    rows = []
    base_l = scoring.ll2_each(fc[ref][k], y[k])
    elo_l = scoring.ll2_each(e[k], y[k])
    blend_l = scoring.ll2_each(fc[f"blend({ref}, Elo)"][k], y[k])
    for name, p in fc.items():
        pk = p[k]
        l = scoring.ll2_each(pk, y[k])
        lofo, _ = scoring.temper_lofo(pk, y[k], g[k])
        r = dict(forecaster=name, ll2=l.mean(), ll2_scaled=lofo.mean(), scale=scoring.temper(pk, y[k])[0], auc=auc(pk, y[k]))
        st = scoring.stack([pk, e[k]], y[k], g[k])
        r["coef_model"], r["se_model"], r["coef_elo"] = st["coef"][0], st["se"][0], st["coef"][1]
        r["stack_lofo"] = st["lofo"].mean()
        for nm, ll in ((f"vs_{ref}", base_l), ("vs_Elo", elo_l), (f"vs_blend", blend_l)):
            if name != nm[3:]:
                b = scoring.paired_bootstrap(l, ll)
                r[nm] = f"{b['diff']:+.3f} [{b['lo']:+.3f}, {b['hi']:+.3f}]"
        if name in sims:
            pa, pb, pdr = (d[f"{name}|p_{c}"].to_numpy() for c in ("A", "B", "draw"))
            r["ll3"] = float(scoring.ll3_each(pa, pb, pdr, res).mean())
            r["draw_said"] = 100 * pdr.mean()
            r["home_said"] = 100 * pa[(d["home"] == "A").to_numpy()].mean()
            xl = (d[f"{name}|x_t1A"] - d[f"{name}|x_t1B"]).to_numpy()
            X = np.column_stack([np.ones(lk.sum()), xl[lk]])
            b, *_ = np.linalg.lstsq(X, lead[lk], rcond=None)
            res_ = lead[lk] - X @ b
            r["lead_slope"] = b[1]
            r["lead_se"] = float(np.sqrt(np.var(res_, ddof=2) / ((xl[lk] - xl[lk].mean()) ** 2).sum()))
            r["lead_r2"] = 1 - res_.var() / lead[lk].var()
            t = d.rename(columns={c: c.split("|", 1)[1] for c in d.columns if c.startswith(f"{name}|")})
            tt = scoring.totals_table(t)
            r["t1_bias"], r["t1_mae"], r["t1_pinball"] = tt["bias"], tt["mae"], tt.get("pinball", np.nan)
        rows.append(r)
    le = scoring.logit(e[lk])
    X = np.column_stack([np.ones(lk.sum()), le])
    b, *_ = np.linalg.lstsq(X, lead[lk], rcond=None)
    elo_r2 = 1 - (lead[lk] - X @ b).var() / lead[lk].var()
    out = pd.DataFrame(rows)
    out.attrs.update(n=len(d), decided=int(k.sum()), elo_lead_r2=elo_r2)
    return out, d


def show(variant, sims, ref=None):
    t, d = table(variant, sims, ref)
    print(f"{t.attrs['n']} held-out Tests, {t.attrs['decided']} decided; Elo log-odds explain {t.attrs['elo_lead_r2']:.3f} of the "
          f"first-innings lead variance")
    print(t.round(3).to_string(index=False))
    return t


def totals_paired(variant, a, b, levels=(0.05, 0.25, 0.5, 0.75, 0.95)):
    """Paired bootstrap (by match) of the first-innings pinball loss of run a against run b (negative: a better)."""
    d = frame(variant, [a, b])
    out = {}
    for s in (a, b):
        per = []
        for side in ("A", "B"):
            q = d[[f"{s}|q{int(100 * l):02d}_t1{side}" for l in levels]].to_numpy()
            y = d[f"t1{side}"].to_numpy()
            ok = np.isfinite(y)
            v = np.full(len(d), np.nan)
            v[ok] = scoring.pinball(q[ok], levels, y[ok])
            per.append(v)
        out[s] = np.nansum(per, 0)
    return scoring.paired_bootstrap(out[a], out[b])
