"""Fit a fold for a variant, with an optional warm start, and build its ratings and simulator parameters.

    python -m models.intl.backtest fit <variant> [fold ...] [--spec JSON] [--warm VARIANT[:FOLD]] [--maxiter N]
    python -m models.intl.backtest import-scratch [dir]

The fit mirrors models.intl.final_fit.main (same weights, design, penalties, optimiser settings and saved
fields) but runs on a fold's sliced data, takes the variant's settings and records the loss per iteration.
"""
# %% imports
import json
import pickle
import shutil
import time
from pathlib import Path

import numpy as np
from scipy.optimize import minimize

from models.intl.backtest import folds, variants
from models.intl.backtest.warm import warm_start_from
from models.intl.fit import KM, build_design, fit_idx, forecast_part, known_at, load, make_fitter, weights

SCRATCH = Path("/tmp/claude-0/s/150086931710/scratchpad/wf")


def load_model(variant, fold, base=None):
    with open(folds.fold_dir(variant, fold, base) / "model.pkl", "rb") as fh:
        return pickle.load(fh)


# %% fit
def run_fit(fitr, W0=None, maxiter=600, tol=1e-9, target=None):
    """L-BFGS on a fitter with final_fit's settings; records the loss per iteration and stops early once the
    loss reaches `target` (if given). A fitter with sized priors (models/intl/priors.py) brings its own solver."""
    if hasattr(fitr, "parts"):
        t0 = time.time()
        fitr.fit(W0, maxiter, tol)
        return [(float(fitr.res.fun), time.time() - t0)], time.time() - t0
    th0 = np.zeros(fitr.p * KM) if W0 is None else np.asarray(W0, float).ravel()
    hist = []
    t0 = time.time()

    def cb(intermediate_result):
        hist.append((float(intermediate_result.fun), time.time() - t0))
        if target is not None and intermediate_result.fun <= target:
            raise StopIteration

    res = minimize(fitr.fg, th0, jac=True, method="L-BFGS-B", callback=cb,
                   options=dict(maxiter=maxiter, maxcor=15, ftol=tol, gtol=1e-6))
    fitr.W = res.x.reshape(fitr.p, KM)
    fitr.res = res
    return hist, time.time() - t0


def fit_fold(variant, fold, spec=None, warm="default", maxiter=None, tol=1e-9, target=None, base=None, do_ratings=True, force=False):
    """Fit one fold of a variant and write model.pkl, ratings.pkl, sim_params.json and meta.json to its directory.
    warm: "default" (the spec's warm variant, same fold, if fitted), None (cold), "variant" or "variant:fold"."""
    spec = variants.get(variant, spec)
    if spec.get("fit_from"):
        return rate_fold(variant, fold, spec, base, force)
    out = folds.link_data(variant, fold, base)
    meta_p = out / "meta.json"
    fp = variants.fingerprint(spec)
    if meta_p.exists() and (out / "sim_params.json").exists() and not force:
        meta = json.loads(meta_p.read_text())
        if meta.get("fingerprint") != fp:
            raise RuntimeError(f"{variant}/{fold} is cached with different settings; use another variant name or force")
        return meta
    H, lam = variants.hyper_of(spec)
    maxiter = maxiter or int(spec.get("maxiter", 600))
    fm = folds.fold_formats(variant, fold, base, spec.get("fmt"))
    with folds.using(fm):
        fmt = fm["test"]
        f = load("test")
        assert f["date"].max() < folds.cut_of(fold), "fold data reaches past the cut-off"
        f = known_at(f, fmt, lam, folds.cut_of(fold))
        ref = f["date"].max()
        idx = fit_idx(f, lam, ref)   # labels (plus the player-recent window start when those blocks are on)
        w = weights(f["date"], ref, H)
        keep = w > 0.01
        fk = f[keep].reset_index(drop=True)
        D, X = build_design(fk, idx, fmt, lam)
        fitr = make_fitter(X, fk["y"].to_numpy(), w[keep], D, lam)
        print(f"[{variant}/{fold}] design n={fitr.n:,} p={D.p:,} H={H}", flush=True)
        W0, src, n_mapped = None, None, 0
        if warm == "default":
            warm = spec.get("warm", "baseline")
            if warm and not (folds.fold_dir(warm, fold, base) / "model.pkl").exists():
                warm = None
        if warm:
            wv, wf = (warm.split(":") + [fold])[:2]
            W0, n_mapped = warm_start_from(load_model(wv, wf, base), D)
            src = f"{wv}:{wf}"
        hist, secs = run_fit(fitr, W0, maxiter, tol, target)
        sd = 1.0 / np.sqrt(fitr.hessian_diag())
        m = dict(W=fitr.W, sd=sd, blocks=D.blocks, p=D.p, half_life=H, lam=lam, ref_date=str(ref.date()), known=str(folds.cut_of(fold).date()),
                 iters=int(fitr.res.nit), loss=float(fitr.res.fun), n=int(fitr.n), idx=idx, fmt="test",
                 given=getattr(fitr, "given", None), priors=getattr(fitr, "sizes", None),
                 secs=secs, warm_from=src, n_warm=n_mapped, history=hist)
        tmp = out / "model.pkl.tmp"
        with open(tmp, "wb") as fh:
            pickle.dump(forecast_part(m), fh)
        tmp.replace(out / "model.pkl")
        print(f"[{variant}/{fold}] fit iters={m['iters']} loss={m['loss']:.1f} {secs:.0f}s warm={src} ({n_mapped:,}/{D.p:,} columns)", flush=True)
        if do_ratings:
            from models.intl import ratings
            ratings.main("test")
    meta = dict(variant=variant, fold=fold, cut=str(folds.cut_of(fold).date()), spec=spec, fingerprint=fp, iters=m["iters"],
                loss=m["loss"], secs=secs, warm_from=src)
    meta_p.write_text(json.dumps(meta, indent=1, default=str))
    return meta


# %% ratings only, on another variant's fit
def rate_fold(variant, fold, spec=None, base=None, force=False):
    """A variant that reuses another variant's fit of the fold (spec["fit_from"]) and rebuilds only the ratings and
    simulator parameters with its own fmt settings (debutant prior, unrated-bowler subtype). The fit and the held-out
    residuals are linked, not copied or refitted."""
    spec = variants.get(variant, spec)
    src = folds.fold_dir(spec["fit_from"], fold, base)
    if not (src / "model.pkl").exists():
        raise RuntimeError(f"{spec['fit_from']}/{fold} has no fit to rate")
    out = folds.link_data(variant, fold, base)
    meta_p = out / "meta.json"
    fp = variants.fingerprint(spec)
    if meta_p.exists() and (out / "sim_params.json").exists() and not force:
        meta = json.loads(meta_p.read_text())
        if meta.get("fingerprint") != fp:
            raise RuntimeError(f"{variant}/{fold} is cached with different settings; use another variant name or force")
        return meta
    for name in ("model.pkl", "resid.parquet"):
        p = out / name
        if p.is_symlink() or p.exists():
            p.unlink()
        if (src / name).exists():
            p.symlink_to((src / name).resolve())
    fm = folds.fold_formats(variant, fold, base, spec.get("fmt"))
    t = time.time()
    with folds.using(fm):
        from models.intl import ratings
        ratings.main("test")
    m = load_model(spec["fit_from"], fold, base)
    meta = dict(variant=variant, fold=fold, cut=str(folds.cut_of(fold).date()), spec=spec, fingerprint=fp, iters=m["iters"],
                loss=m["loss"], secs=time.time() - t, warm_from=None, fit_from=spec["fit_from"])
    meta_p.write_text(json.dumps(meta, indent=1, default=str))
    print(f"[{variant}/{fold}] ratings rebuilt on {spec['fit_from']}'s fit ({meta['secs']:.0f}s)", flush=True)
    return meta


# %% import the scratch fits as the baseline
def import_scratch(src=SCRATCH, variant="baseline", fold_list=None, base=None):
    """Copy the scratch walk-forward fits (model.pkl, ratings.pkl, sim_params.json) in as a variant, after
    checking that the scratch fold's sliced data matches the harness's own slice row for row."""
    import pyarrow.parquet as pq
    spec = variants.get(variant)
    for fold in fold_list or folds.FOLDS:
        s = Path(src) / fold
        out = folds.link_data(variant, fold, base)
        for key in ("test", "odi"):
            for name in folds.DATA_FILES:
                a = pq.ParquetFile(s / "data/processed/intl" / key / name).metadata.num_rows
                b = pq.ParquetFile(folds.data_dir(fold, key, base) / name).metadata.num_rows
                if a != b:
                    raise RuntimeError(f"{fold} {key}/{name}: scratch slice has {a} rows, harness slice {b}")
        shutil.copy(s / "data/processed/intl/test/model.pkl", out / "model.pkl")
        shutil.copy(s / "data/processed/intl/test/ratings.pkl", out / "ratings.pkl")
        shutil.copy(s / "docs/models/test/data/sim_params.json", out / "sim_params.json")
        with open(out / "model.pkl", "rb") as fh:
            m = pickle.load(fh)
        meta = dict(variant=variant, fold=fold, cut=str(folds.cut_of(fold).date()), spec=spec, fingerprint=variants.fingerprint(spec),
                    iters=m["iters"], loss=m["loss"], secs=None, warm_from=None, imported_from=str(s))
        if variants.fingerprint(spec) != json.dumps({"half_life": m["half_life"], "lam": m["lam"], "fmt": {}}, sort_keys=True):
            raise RuntimeError(f"{fold}: scratch fit settings differ from the {variant} spec")
        (out / "meta.json").write_text(json.dumps(meta, indent=1, default=str))
        print(f"[{variant}/{fold}] imported from {s}")
