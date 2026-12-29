"""Final fit on all data with the adopted hyper-parameters; saves coefficients and Laplace SDs.

Usage: python -m models.intl.final_fit odi|test [maxiter]
"""
# %% imports
import json
import os
import pickle
import sys

import numpy as np

from models.intl import records
from models.intl.config import FORMATS, STATIC, sized
from models.intl.fit import drawn_in, fit_model, forecast_part, known_at, load, saved


def hyper(fmt):
    """Adopted configuration (tracked, so a fresh clone reproduces the model); defaults until one is adopted. A file with "priors"
    names the terms of the fit and the file that holds the size of each one's prior."""
    p = STATIC / f"hyper_{fmt.key}.json"
    if p.exists():
        h = json.loads(p.read_text())
        return float(h["half_life"]), sized(h["terms"], h["priors"], **h.get("more", {})) if "priors" in h else {k: v for k, v in h["lam"].items() if v is not None}
    return fmt.default_half_life, dict(fmt.default_lam)


def narrowing(fmt):
    """How far the adopted design draws men in (narrow.py), or nothing."""
    p = STATIC / f"hyper_{fmt.key}.json"
    return json.loads(p.read_text()).get("narrow") if p.exists() else None


def main(key, maxiter=800, tol=1e-9, out_name="model.pkl", before=None):
    fmt = FORMATS[key]
    f = load(key)
    idx = None
    if before is not None:   # forward-holdout model: same design, trained on deliveries before the cut-off
        from models.intl.fit import indices
        idx = indices(f)
        f = f[f["date"] < before].reset_index(drop=True)
    H, lam = hyper(fmt)
    known = before or (str(records.as_of(records.load(fmt.proc)).date()) if "dom" in lam else None)   # the date of the outside records
    f = known_at(f, fmt, lam, known)
    ref = f["date"].max()
    fitr, D, idx = fit_model(f, fmt, lam, H, ref, idx=idx, maxiter=maxiter, tol=tol, verbose=True)
    sd = 1.0 / np.sqrt(fitr.hessian_diag())
    out = dict(W=fitr.W, sd=sd, blocks=D.blocks, p=D.p, half_life=H, lam=lam, ref_date=str(ref.date()),
               iters=int(fitr.res.nit), loss=float(fitr.res.fun), n=int(fitr.n), idx=idx, fmt=key, known=known, **saved(fitr, fitr.frame))
    tmp = fmt.proc / (out_name + ".tmp")
    with open(tmp, "wb") as fh:
        pickle.dump(drawn_in(forecast_part(out), fitr.frame, fmt, narrowing(fmt)), fh)
    os.replace(tmp, fmt.proc / out_name)
    print(f"{key}: final fit H={H} iters={out['iters']} n={out['n']:,} p={D.p:,} -> {out_name}")


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 800)
