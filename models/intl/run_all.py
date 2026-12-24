"""One-command pipeline for the Test and ODI models.

    python -m models.intl.run_all [odi] [test] [--force] [--retune] [--skip-download] [--skip-schedule]

The Test build also reads two tracked files made from the walk-forward backtest (models/intl/backtest), which it
does not re-run: static/shocks_test.json (held-out shock sizes; refresh with
`python -m models.intl.uncertainty.sizing --write-static baseline`) and static/walkforward_test.json (the evidence
shown under Diagnostics; refresh with `python -m models.intl.backtest.snapshot`).

Steps are cached on their output files; --force rebuilds everything downstream of the download and --retune
re-runs the walk-forward search (slow: about 1.5 hours a format on 4 cores). The adopted configuration is
models/intl/static/hyper_<format>.json. The search runs only when asked for or when that file is missing; a retune
with the file in place only refreshes the evidence shown under Diagnostics (`python -m models.intl.tune <format>
adopt` writes the file from the search). Without the search files Diagnostics keeps the last build's evidence rows.

Needs numpy, pandas, scipy, numba, scikit-learn, pyarrow, pyreadr (not in requirements-lock.txt: use a
virtualenv) and node on the PATH for the simulator.
"""
# %% imports
import sys
import time
import urllib.request

from models.intl import records
from models.intl.config import FORMATS, META_RDA, PEOPLE

META_URL = "https://raw.githubusercontent.com/robjhyndman/cricketdata/master/data/player_meta.rda"


def step(name, outputs, fn, force=False, inputs=()):
    newest_in = max([p.stat().st_mtime for p in inputs if p.exists()] or [0])
    if not force and all(o.exists() for o in outputs) and min(o.stat().st_mtime for o in outputs) >= newest_in:
        print(f"[cached] {name}")
        return
    t = time.time()
    print(f"[run] {name}", flush=True)
    fn()
    print(f"[done] {name} {time.time() - t:.0f}s", flush=True)


# %% the data both formats read
def data(force=False, download=True):
    """Cricsheet's files, every man's record in them, and both formats' deliveries and model frames."""
    if download:   # records.ZIP: every men's match on Cricsheet, domestic cricket and T20s included (130 MB)
        urls = {PEOPLE: "https://cricsheet.org/register/people.csv", META_RDA: META_URL,
                records.ZIP: f"https://cricsheet.org/downloads/{records.ZIP.name}"}
        urls.update({FORMATS[k].zip: f"https://cricsheet.org/downloads/{FORMATS[k].zip_name}" for k in ("odi", "test")})
        for path, url in urls.items():
            if force or not path.exists():
                print(f"[download] {url}")
                path.parent.mkdir(parents=True, exist_ok=True)
                urllib.request.urlretrieve(url, path)
    from models.intl import ingest, prep
    known = FORMATS["test"].proc.parent / records.NAME
    if records.ZIP.exists():   # what every man has done outside the format; without the archive the fits go on without it
        step("records outside the format", [known], lambda: records.build(known), force, [records.ZIP])
    # both formats are ingested first: each one's priors read the other's record
    for k in ("odi", "test"):
        fmt = FORMATS[k]
        step(f"{k}: ingest", [fmt.proc / "balls.parquet", fmt.proc / "matches.parquet"], lambda k=k: ingest.main(k), force, [fmt.zip])
    for k in ("odi", "test"):
        fmt = FORMATS[k]
        other = FORMATS["test" if k == "odi" else "odi"]
        step(f"{k}: model frame", [fmt.proc / "frame.parquet"], lambda k=k: prep.build(k), force,
             [fmt.proc / "balls.parquet", other.proc / "balls.parquet"])


# %% one format's fit and exports
def build(k, force=False, retune=False):
    from models.intl import diagnostics, elo_blend, export, final_fit, holdout, parity, ratings, tune
    fmt = FORMATS[k]
    ex, pr = fmt.export, fmt.proc
    set_ = (final_fit.STATIC / f"hyper_{k}.json").exists()
    if retune and set_ and "priors" in final_fit.hyper(fmt)[1]:
        raise SystemExit(f"{k}: this model's priors are sized, not searched for (python -m models.intl.priors)")
    if retune or not set_:
        for rnd in (1, 2):
            tune.run(k, rnd)
        if not set_:
            tune.adopt(k)   # a tracked hyper file is never overwritten: delete it to adopt a new search
    sizes = [p for p in (final_fit.STATIC / f"priors_{k}.json",) if p.exists()]
    step(f"{k}: final fit", [pr / "model.pkl"], lambda: final_fit.main(k), force, [pr / "frame.parquet", final_fit.STATIC / f"hyper_{k}.json"] + sizes)
    static_in = [final_fit.STATIC / x for x in (fmt.shock_file,) if x]   # Tests: held-out shock sizes (tracked)
    if "priors" not in final_fit.hyper(fmt)[1]:      # a model with sized priors has its swings from the fit, and its evidence from the confirmation
        step(f"{k}: walk-forward holdout", [pr / "holdout_eta.npz"], lambda: holdout.main(k), force, [pr / "frame.parquet", final_fit.STATIC / f"hyper_{k}.json"])
        static_in.append(pr / "holdout_eta.npz")
    step(f"{k}: ratings + sim params", [pr / "ratings.pkl", ex / "sim_params.json"], lambda: ratings.main(k), force, [pr / "model.pkl"] + static_in)
    step(f"{k}: the simulator against the fit", [pr / "parity.json"], lambda: parity.main(k), force, [ex / "sim_params.json"])
    # ratings for the optional Elo blend (models/intl/elo_blend.py), off unless switched on
    step(f"{k}: Elo ratings", [ex / "elo.json"], lambda: elo_blend.write(k), force or not elo_blend.is_current(k))
    step(f"{k}: players, teams, grounds", [ex / "players.json", ex / "teams.json", ex / "venues.json", ex / "ids.json"],
         lambda: export.main(k), force, [pr / "ratings.pkl"])
    step(f"{k}: diagnostics", [ex / "diagnostics.json"], lambda: diagnostics.main(k), force,
         [ex / "sim_params.json", ex / "teams.json", final_fit.STATIC / f"walkforward_{k}.json"])


# %% everything
def main(argv):
    from models.intl import meta, method, schedule
    keys, args = [a for a in argv if a in FORMATS] or ["odi", "test"], set(argv)
    data("--force" in args, "--skip-download" not in args)
    for k in keys:
        build(k, "--force" in args, "--retune" in args)
    if "--skip-schedule" not in args:
        schedule.main(keys)
    for k in keys:
        method.main(k)
        meta.main(k)


if __name__ == "__main__":
    main(sys.argv[1:])
