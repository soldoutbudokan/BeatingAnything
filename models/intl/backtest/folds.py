"""Walk-forward folds: cut-offs, scoring windows, the cache layout and fold-specific format records.

A fold is trained on deliveries before its cut-off and scored on the six months after it. Everything a fold
writes lives under data/processed/intl/backtest/ (gitignored):

    _data/<fold>/{test,odi}/        processed data sliced to before the cut-off (shared by every variant)
    <variant>/<fold>/               model.pkl, ratings.pkl, sim_params.json, meta.json, resid.parquet,
                                    sim_<name>.parquet, plus links to the fold's sliced test data
    elo.parquet                     results-only Elo benchmark
"""
# %% imports
import contextlib
import dataclasses
import json
import os
import shutil
from pathlib import Path

import pandas as pd

from models.intl import config, records

BASE = config.ROOT / "data" / "processed" / "intl" / "backtest"
LIVE = config.ROOT / "data" / "processed" / "intl"
CUTS = {"h2023a": "2023-01-01", "f2023": "2023-07-01", "h2024a": "2024-01-01", "f2024": "2024-07-01",
        "h2025a": "2025-01-01", "f2025": "2025-07-01", "h2026a": "2026-01-01", "h2026b": "2026-07-01"}
# eight earlier folds for more held-out Tests (added 20 December 2026). They are used only when the environment
# variable BACKTEST_FOLDS is "ext"; the published tables are on the eight above. The hyperparameters and the
# simulator were chosen on 2023-26 data, so these folds are fresh for match outcomes but not for those choices.
EARLY = {"h2019a": "2019-01-01", "f2019": "2019-07-01", "h2020a": "2020-01-01", "f2020": "2020-07-01",
         "h2021a": "2021-01-01", "f2021": "2021-07-01", "h2022a": "2022-01-01", "f2022": "2022-07-01"}
EXT = os.environ.get("BACKTEST_FOLDS", "") == "ext"
STANDARD = list(CUTS)
CUTS = {**EARLY, **CUTS}
FOLDS = list(CUTS) if EXT else STANDARD
TAG = "_ext" if EXT else ""   # suffix of files that depend on the fold set (the Elo benchmark)
# four yearly cut-offs before all of them, for choosing model settings (22 December 2026): never scored as results
TUNE = {"y2015": "2015-01-01", "y2016": "2016-01-01", "y2017": "2017-01-01", "y2018": "2018-01-01"}
MONTHS = 6
DATA_FILES = ("balls.parquet", "matches.parquet", "frame.parquet")
COPY_FILES = ("styles.parquet", "prep.json")


# %% windows and paths
def cut_of(fold):
    return pd.Timestamp(TUNE.get(fold) or CUTS[fold])


def window(fold, months=None):
    """(start, end) of the matches a fold scores: the cut-off and `months` after it (MONTHS; a year for a tuning fold)."""
    c = cut_of(fold)
    return c, c + pd.DateOffset(months=months or (12 if fold in TUNE else MONTHS))


def data_dir(fold, key="test", base=None):
    return Path(base or BASE) / "_data" / fold / key


def fold_dir(variant, fold, base=None):
    return Path(base or BASE) / variant / fold


# %% sliced data
def slice_data(fold, base=None, live=None, force=False):
    """Write the processed test and ODI data with every row before the fold's cut-off. Returns the test dir."""
    cut = cut_of(fold)
    live = Path(live or LIVE)
    for key in ("test", "odi"):
        src, dst = live / key, data_dir(fold, key, base)
        dst.mkdir(parents=True, exist_ok=True)
        for name in DATA_FILES:
            if force or not (dst / name).exists():
                d = pd.read_parquet(src / name)
                tmp = dst / (name + ".tmp")
                d[d["date"] < cut].to_parquet(tmp, index=False)
                tmp.replace(dst / name)
        for name in COPY_FILES:
            if force or not (dst / name).exists():
                shutil.copy(src / name, dst / name)
                if (key, name) == ("test", "prep.json"):
                    own_overs(dst)
        r = records.load(src)
        if r is not None and (force or not (dst / records.NAME).exists()):   # matches that had ended by the cut-off
            tmp = dst / (records.NAME + ".tmp")
            r[r["last"] < cut].to_parquet(tmp, index=False)
            tmp.replace(dst / records.NAME)
    return data_dir(fold, "test", base)


def own_overs(d):
    """Replace the table of overs a Test has room for, in a fold's data, with one estimated on the fold's own matches, and the
    frame's columns that rest on it."""
    from models.intl import prep
    m, f = pd.read_parquet(d / "matches.parquet"), pd.read_parquet(d / "frame.parquet")
    side = json.loads((d / "prep.json").read_text())
    side["avail_q"] = prep.overs_available(m)
    tmp = d / "frame.parquet.tmp"
    f.assign(**prep.time_left(f, m, side["avail_q"])).to_parquet(tmp, index=False)
    tmp.replace(d / "frame.parquet")
    (d / "prep.json").write_text(json.dumps(side))


def link_data(variant, fold, base=None):
    """A variant's fold directory: links to the fold's sliced test data, so the pipeline finds data and model together."""
    out = fold_dir(variant, fold, base)
    out.mkdir(parents=True, exist_ok=True)
    src = slice_data(fold, base)
    for name in (*DATA_FILES, *COPY_FILES, records.NAME):
        p = out / name
        if not p.exists() and (src / name).exists():
            p.symlink_to(src / name)
    return out


# %% format records pointed at a fold
def fold_formats(variant, fold, base=None, fmt_over=None):
    """Test and ODI format records whose data and export paths are the fold's; the rated pool and reference
    deliveries sit as far behind the cut-off as they do in the live build."""
    c = cut_of(fold)
    # the live record's adopted simulator inputs are pinned off, so a fold builds what the baseline folds were built
    # with unless its spec switches them on; the static held-out shock file pools every fold and is never read here
    test = dataclasses.replace(config.TEST, proc_dir=str(fold_dir(variant, fold, base)), export_dir=str(fold_dir(variant, fold, base)),
                               pool_since=str((c - pd.DateOffset(months=48)).date()),
                               ref_since=str((c - pd.DateOffset(months=58)).date()), debut_prior="", sub_unrated=False, captain=False, next_man=False, shock_file="")
    if fmt_over:
        if fmt_over.get("shock_file"):
            raise ValueError("a backtest fold cannot read the static shock file: it is sized on every fold's held-out matches")
        test = dataclasses.replace(test, **fmt_over)
    odi = dataclasses.replace(config.ODI, proc_dir=str(data_dir(fold, "odi", base)), export_dir=str(fold_dir(variant, fold, base) / "odi"))
    return {"test": test, "odi": odi}


@contextlib.contextmanager
def using(formats):
    """Point config.FORMATS at the given records for the duration of the block (the pipeline looks formats up
    there by key), then put the live ones back."""
    old = dict(config.FORMATS)
    config.FORMATS.update(formats)
    try:
        yield formats
    finally:
        config.FORMATS.clear()
        config.FORMATS.update(old)
