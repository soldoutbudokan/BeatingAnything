"""Forward-holdout model: same design and hyper-parameters as the final fit, trained on deliveries before
the tuning cut-off (1 June 2025). Used for out-of-sample diagnostics (per-ball, player-level, match-level)."""
# %% imports
import pickle

import numpy as np
import pandas as pd

from models.ipl.config import CLASSES, PROC, REF
from models.ipl.final_fit import best_hyper, saved
from models.ipl.fit import build_design, fit_model, indices, load, predict_eta, probs_from_eta
from models.ipl.tune import CUTOFF, map_env


def forecast(path, f, cov):
    """Chances of the outcomes of the deliveries f from a saved fit, its swings unknown. A league season it has not met is like that league's last."""
    from models.ipl.ratings import Model
    M = Model(path)
    seasons, met = f["comp_season"].astype(str), {s.split("|")[0] for s in M.comp_seasons}
    f = f.assign(comp_season=seasons.map({s: M.seen(s) if s.split("|")[0] in met else s for s in seasons.unique()}))
    _, X = build_design(f, cov, *M.idx, opts=M.m.get("opts"))
    return probs_from_eta(predict_eta(X, np.delete(M.W, REF, axis=1)))


def main():
    f, cov = load()
    idx = indices(f)
    train = f[f["date"] < CUTOFF].reset_index(drop=True)
    test = map_env(train, f[f["date"] >= CUTOFF].reset_index(drop=True))
    H, lam, _ = best_hyper()
    fitr, D, idx = fit_model(train, cov, lam, H, train["date"].max(), maxiter=800, idx=idx, tol=1e-9,
                             checkpoint=PROC / "holdout_ckpt.npy")
    with open(PROC / "model_holdout.pkl", "wb") as fh:
        pickle.dump(saved(fitr, D, idx, H, lam, train["date"].max(), cutoff=str(CUTOFF.date())), fh)
    P = forecast(PROC / "model_holdout.pkl", test, cov)
    out = pd.DataFrame(P.astype("float32"), columns=[f"p_{c}" for c in CLASSES])
    for c in ("y", "match_id", "innings", "runs_total", "batter", "bowler", "phase"):
        out[c] = test[c].to_numpy()
    out["comp"] = test["comp"].astype(str).to_numpy()
    out.to_parquet(PROC / "holdout_pred.parquet", index=False)
    y = out["y"].to_numpy()
    ll = -np.log(np.clip(P[np.arange(len(y)), y], 1e-12, 1))
    ipl = out["comp"].to_numpy() == "IPL"
    print(f"holdout fit iters={fitr.res.nit} ll_all={ll.mean():.5f} ll_ipl={ll[ipl].mean():.5f}")


if __name__ == "__main__":
    main()
