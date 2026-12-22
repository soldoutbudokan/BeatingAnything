"""Command line for the walk-forward backtest.

    python -m models.intl.backtest import-scratch [DIR]          scratch fold fits in as variant "baseline"
    python -m models.intl.backtest elo                           rebuild the Elo benchmark
    python -m models.intl.backtest fit VARIANT [FOLD ...] [--spec JSON] [--warm V[:F]|none] [--maxiter N]
                                                                 (a variant with fit_from only rebuilds ratings on that fit)
    python -m models.intl.backtest resid VARIANT [FOLD ...]
    python -m models.intl.backtest sim VARIANT [FOLD ...] [--name NAME] [--n 3000] [--cli PATH] [--edit MODULE:FUNC]
                                                                 [--job-edit MODULE:FUNC]
    python -m models.intl.backtest run VARIANT [FOLD ...] [...]  fit, resid and sim in turn
    python -m models.intl.backtest report ENTRY [ENTRY ...] [--market PATH] [--detail] [--toss] [--folds F1,F2]

FOLD defaults to all eight. ENTRY is VARIANT or VARIANT:SIMNAME. --edit names a function edit(sim_params, fold);
--job-edit a function job_edit(job, row, fold) called on every match's jobs (row: the match's facts and "variant").
"""
# %% imports
import argparse
import importlib
import sys

from models.intl.backtest import elo, fitting, folds, report, resid, simulate


# %% main
def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m models.intl.backtest")
    ap.add_argument("cmd", choices=["import-scratch", "elo", "fit", "resid", "sim", "run", "report"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--spec")
    ap.add_argument("--warm", default="default")
    ap.add_argument("--maxiter", type=int)
    ap.add_argument("--name", default="base")
    ap.add_argument("--n", type=int, default=3000)
    ap.add_argument("--cli", default=str(simulate.CLI))
    ap.add_argument("--edit")
    ap.add_argument("--job-edit")
    ap.add_argument("--plans", choices=["before", "real"], default="before")
    ap.add_argument("--params", help="start from the fold's sim_params_<PARAMS>.json, saved by an earlier --edit")
    ap.add_argument("--procs", type=int, default=3)
    ap.add_argument("--market")
    ap.add_argument("--detail", action="store_true")
    ap.add_argument("--toss", action="store_true")
    ap.add_argument("--folds")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "import-scratch":
        fitting.import_scratch(*(a.args[:1] or [fitting.SCRATCH]))
        return
    if a.cmd == "elo":
        elo.build()
        return
    if a.cmd == "report":
        report.main(a.args, a.folds.split(",") if a.folds else None, a.market, a.detail, a.toss)
        return
    variant, fl = a.args[0], a.args[1:] or folds.FOLDS
    edit = job_edit = None
    if a.edit:
        mod, fn = a.edit.split(":")
        edit = getattr(importlib.import_module(mod), fn)
    if a.job_edit:
        mod, fn = a.job_edit.split(":")
        job_edit = getattr(importlib.import_module(mod), fn)
    for f in fl:
        if a.cmd in ("fit", "run"):
            fitting.fit_fold(variant, f, a.spec, None if a.warm == "none" else a.warm, a.maxiter, force=a.force)
        if a.cmd in ("resid", "run"):
            resid.resid_fold(variant, f, force=a.force)
        if a.cmd in ("sim", "run"):
            simulate.simulate_fold(variant, f, a.name, edit, a.cli, a.n, procs=a.procs, force=a.force, job_edit=job_edit,
                                   plans=a.plans, params=a.params)


if __name__ == "__main__":
    main(sys.argv[1:])
