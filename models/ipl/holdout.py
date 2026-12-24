"""The fit behind the out-of-sample diagnostics (per ball, by player, by match): the design of the final fit on earlier deliveries only.
The design with sized priors is checked on the walk-forward fold of the last IPL season (models/ipl/walkforward.py), fitted on what was
bowled before that season; the older design on a fit of the deliveries before its tuning cut-off, 1 June 2025."""
# %% imports
import pickle
from types import SimpleNamespace

import numpy as np
import pandas as pd

from models.ipl import walkforward as wf
from models.ipl.config import CLASSES, NEXT, PROC, REF
from models.ipl.final_fit import best_hyper, saved
from models.ipl.fit import build_design, fit_model, indices, load, predict_eta, probs_from_eta
from models.ipl.tune import CUTOFF, map_env


def fold():
    """What the checks go by: sized (which design), season (the IPL season replayed), cut (the first day held out), and the files of the fit
    (model), of the men's covariates as of that day (cov, None in the older design) and of the simulator's parameters (params)."""
    season = int(NEXT.split("|")[1]) - 1
    if not best_hyper()[1].get("priors"):
        return SimpleNamespace(sized=False, season=season, cut=CUTOFF, model=PROC / "model_holdout.pkl", cov=None, params=PROC / "sim_params_holdout.json")
    with wf.design("_t20"):
        return SimpleNamespace(sized=True, season=season, cut=wf.cutoff(wf.ipl_matches(), season), model=wf.model_path(season), cov=wf.cov_path(season), params=wf.params_path(season))


def forecast(path, f, cov):
    """Chances of the outcomes of the deliveries f from a saved fit, its swings unknown. A league season it has not met is like that league's last."""
    from models.ipl.ratings import Model
    M = Model(path)
    seasons, met = f["comp_season"].astype(str), {s.split("|")[0] for s in M.comp_seasons}
    f = f.assign(comp_season=seasons.map({s: M.seen(s) if s.split("|")[0] in met else s for s in seasons.unique()}))
    _, X = build_design(f, cov, *M.idx, opts=M.m.get("opts"))
    return probs_from_eta(predict_eta(X, np.delete(M.W, REF, axis=1)))


def main():
    (f, cov), F = load(), fold()
    train, test = f[f["date"] < F.cut].reset_index(drop=True), f[f["date"] >= F.cut].reset_index(drop=True)
    if F.sized:
        with wf.design("_t20"):
            if not F.model.exists():
                wf.fit_fold(F.season, f, cov, warm=wf.first_start())
            if not F.params.exists():
                wf.write_params(F.season, f)
        cov = pd.read_parquet(F.cov)
    else:
        test = map_env(train, test)
        H, lam, _ = best_hyper()
        fitr, D, idx = fit_model(train, cov, lam, H, train["date"].max(), maxiter=800, idx=indices(f), tol=1e-9,
                                 checkpoint=PROC / "holdout_ckpt.npy")
        with open(F.model, "wb") as fh:
            pickle.dump(saved(fitr, D, idx, H, lam, train["date"].max(), cutoff=str(F.cut.date())), fh)
    P = forecast(F.model, test, cov)
    out = pd.DataFrame(P.astype("float32"), columns=[f"p_{c}" for c in CLASSES])
    for c in ("y", "match_id", "innings", "runs_total", "batter", "bowler", "phase"):
        out[c] = test[c].to_numpy()
    out["comp"] = test["comp"].astype(str).to_numpy()
    out.to_parquet(PROC / "holdout_pred.parquet", index=False)
    y = out["y"].to_numpy()
    ll = -np.log(np.clip(P[np.arange(len(y)), y], 1e-12, 1))
    ipl = out["comp"].to_numpy() == "IPL"
    print(f"held out from {F.cut.date()}: {len(y):,} deliveries, ll_all={ll.mean():.5f} ll_ipl={ll[ipl].mean():.5f}")


if __name__ == "__main__":
    main()
