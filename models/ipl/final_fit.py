"""Final fit on all data with the tuned hyper-parameters; saves coefficients and Laplace SDs."""
# %% imports
import json
import pickle

import numpy as np
import pandas as pd

from models.ipl.config import PROC, STATIC
from models.ipl.fit import DEFAULT_LAM, fit_model, load


HYPER = STATIC / "hyper_t20.json"  # the adopted configuration (tracked, so a fresh clone reproduces the model); until December 29, 2026: hyper.json


def best_hyper(path=None):
    """(half-life, penalties, the file's content) of the adopted configuration, or of the one in `path`. A file with "priors" holds the terms
    of the newer design (models/ipl/design.py), whose sizes are in models/intl/static/priors_<name>.json."""
    path = path or HYPER
    if path.exists():
        h = json.loads(path.read_text())
        if "priors" in h:
            from models.intl.config import sized
            return h["half_life"], sized(h["terms"], h["priors"], **h.get("more", {})), h
        return h["half_life"], h["lam"], h
    # no adopted configuration: the latest search on the current design takes precedence
    p = next((q for q in (PROC / "tuning_r7.json", PROC / "tuning_r6.json", PROC / "tuning_r3.json",
                          PROC / "tuning_r2.json", PROC / "tuning.json") if q.exists()), None)
    if p is None:
        return 2.5, DEFAULT_LAM, None
    res = [r for r in json.loads(p.read_text()) if r["lam"]["bat"] < 1e8]
    r = min(res, key=lambda r: r["ll_ipl"] + r["ll_all"])  # IPL holdout and all-T20 holdout weighted equally
    return r["half_life"], r["lam"], r


# %% fit
def saved(fitr, D, idx, H, lam, ref, **more):
    """What a saved fit holds: the layout models.ipl.ratings.Model reads."""
    out = dict(W=fitr.W, sd=1.0 / np.sqrt(fitr.hessian_diag()), blocks=D.blocks, p=D.p, half_life=H, lam=lam, ref_date=str(pd.Timestamp(ref).date()),
               iters=int(fitr.res.nit), loss=float(fitr.res.fun), n=int(fitr.n), idx=idx, opts=getattr(fitr, "opts", None), **more)
    if lam.get("priors"):
        from models.intl.fit import saved as sizes
        out.update(sizes(fitr, fitr.frame))
    return out


def drawn_in(m, f, cov, sizes):
    """A saved fit of the newer design with "shift", what draws its men and grounds in to where the next season's deliveries have them
    (models/intl/narrow.py): {"W", "given": (rows of the forecast's coefficients, what is added)}, put on by ratings.Model. The average man and ground are
    those of the IPL's last two years. f: the deliveries it was fitted on; sizes: hyper_t20.json "narrow", or nothing."""
    from models.intl.fit import forecast_part
    from models.intl.narrow import SINCE, narrow
    from models.ipl.fit import build_design
    if not sizes:
        return m
    counted = (f["comp"].astype(str) == "IPL") & (f["date"] > f["date"].max() - pd.Timedelta(days=SINCE))
    q = forecast_part({**m, "idx": {}})
    d = narrow(q, f, lambda rows: build_design(rows, cov, *m["idx"], opts={**m["opts"], "lam": q["lam"]}), sizes, counted.to_numpy())
    shift = {}
    for k in ("W", "given"):
        x = d[k] - q[k]
        rows = np.flatnonzero(np.abs(x).max(1) > 0)
        shift[k] = (rows, x[rows].astype(np.float32))
    return {**m, "shift": shift, "narrowed": dict(sizes)}


def last_fold():
    """(coefficients, blocks) of the last walk-forward fold of the design, to start from, or None. The fit has one answer: this saves steps."""
    from models.ipl import walkforward as wf
    with wf.design("_t20"):
        p = max(PROC.glob("model_wf_t20_20??.pkl"), default=None)
        return wf.warm_of(p) if p else None


def main(maxiter=1000):
    f, cov = load()
    H, lam, r = best_hyper()
    ref = f["date"].max()
    fitr, D, idx = fit_model(f, cov, lam, H, ref, maxiter=maxiter, **(dict(start=last_fold(), tol=1e-8) if "priors" in lam else dict(tol=1e-10, checkpoint=PROC / "final_fit_ckpt.npy")))
    out = drawn_in(saved(fitr, D, idx, H, lam, ref), f, cov, (r or {}).get("narrow"))
    with open(PROC / "model.pkl.tmp", "wb") as fh:
        pickle.dump(out, fh)
    import os
    os.replace(PROC / "model.pkl.tmp", PROC / "model.pkl")
    (PROC / "final_fit_ckpt.npy").unlink(missing_ok=True)
    print(f"final fit H={H} iters={out['iters']} n={out['n']:,} p={D.p:,}")


if __name__ == "__main__":
    main()
