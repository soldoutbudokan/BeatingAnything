"""Try a change to the ball model: fit it on walk-forward folds and score the balls each fold held out.

A variant is the published ODI or Test settings with some penalties changed, added or dropped (None). Each fold's fit starts
from the unchanged model's solution, so a variant takes a minute or two. The held-out balls are priced with everything frozen
at the cut-off (the side's Elo too), as a published build would.

    python -m models.intl.backtest.lab odi base y2015 y2016 y2017 y2018
    python -m models.intl.backtest.lab odi elo y2015 ...
    python -m models.intl.backtest.lab odi table base elo -- y2015 y2016 y2017 y2018
    python -m models.intl.backtest.lab test score base y2015 ...        (a saved fit's held-out balls again)
"""
# %% imports
import json
import pickle
import sys
import time

import numpy as np
import pandas as pd

from models.intl import config, elo_blend, records
from models.intl.backtest import folds, odi
from models.intl.config import CLASSES, FULL_MEMBERS

RUNS = {"r0": 0, "r1": 1, "r2": 2, "r3": 3, "r4": 4, "r6": 6}
BASE = {"odi": (odi.HALF_LIFE, odi.LAM), "test": (14.0, None)}

# name: penalties changed, added or (None) dropped; "half_life" is the memory in years; "frame" the definition of the roles; "warm"
# the variant whose fit it starts from (base unless given). "base" is the model as it stood on 20 December 2026, so its roles are
# the old ones whatever prep.py now makes.
VARIANTS = {
    "base": dict(frame="old"),
    # Tests, 22 December 2026 (reports/cricket-fresh-eyes-declaration-2026-12-22.md, part C)
    "roles": dict(frame="new"),
    "exp200": dict(frame="new", exp_x=200.0),
    "exponly": dict(frame="new", exp_x=1e6),
    # penalties: a first try at heavier ones (size1, which named three parts by keys of its own), then each block's own from the
    # spread of its coefficients (marginal likelihood, on the 2018 fold's training data; size2)
    "size1": dict(frame="new", warm="exp200", exp_x=500.0, ridge_bat_exp_all=500.0, ridge_bowl_exp_all=500.0, ridge_bat_age=500.0,
                  ridge_bowl_age=500.0, ridge_bat_team=200.0, ridge_bowl_team=60.0, bowl_split=250.0, comp=30.0, rw_gs=1500.0, gs=10.0,
                  sit=15.0, cell=60.0, bat=80.0, bat_wkt_mult=0.5, bowl=80.0, xf=20.0),
    "size2": dict(frame="new", warm="size1", exp_x=1000.0, cell=120.0, venue=400.0, bat=50.0, bat_split=170.0, bowl=160.0, bowl_split=190.0,
                  bat_type=220.0, ridge_io=20.0, ridge_ipw=20.0, ridge_bf=10.0, ridge_mo=35.0, ridge_mo_spin=70.0, ridge_lead3=12.0,
                  ridge_pos12=18.0, ridge_need4=16.0, ridge_rr4=18.0, ridge_spell=30.0, ridge_tail=20.0, ridge_sub=2.0, ridge_sub_lhb=30.0,
                  ridge_sub_ph=70.0, ridge_gs_ph=200.0, ridge_gs_spin=90.0, ridge_comp=35.0, ridge_comp_spin=60.0, ridge_comp_ph=120.0,
                  ridge_venue_late=750.0, ridge_venue_spin=1200.0, ridge_bat_role=5.0, ridge_bowl_role=5.0, ridge_bat_exp_all=20.0,
                  ridge_bowl_exp_all=30.0, ridge_bat_age=20.0, ridge_bowl_age=50.0, ridge_bat_team=80.0, ridge_bowl_team=110.0,
                  ridge_bowl_xf=30.0),
    # the better penalty of the two for each part, by the size it had on held-out balls
    "size3": dict(frame="new", warm="size2", exp_x=1000.0, ridge_bat_exp_all=20.0, ridge_bowl_exp_all=100.0, ridge_bat_age=200.0,
                  ridge_bowl_age=800.0, ridge_bat_team=300.0, ridge_bowl_team=70.0, bat=110.0, bat_wkt_mult=0.25, bowl=80.0, bowl_split=280.0,
                  xf=20.0, ridge_bowl_xf=40.0, gs=10.0, rw_gs=1500.0, ridge_comp=35.0, ridge_comp_spin=60.0, ridge_comp_ph=120.0,
                  venue=450.0, ridge_venue_late=900.0, ridge_venue_spin=1200.0, cell=150.0, ridge_io=25.0, ridge_ipw=25.0, ridge_bf=12.0,
                  ridge_mo=45.0, ridge_mo_spin=90.0, ridge_lead3=16.0, ridge_pos12=24.0, ridge_need4=20.0, ridge_rr4=24.0, ridge_spell=40.0,
                  ridge_tail=25.0),
    # ODIs, the same day (part sizes on held-out balls); then deliveries of their own kind, and careers older than the data
    "osize1": dict(frame="new", warm="roles", exp_x=500.0, ridge_bat_exp_all=500.0, ridge_bowl_exp_all=500.0, ridge_bat_age=200.0,
                   ridge_bowl_age=150.0, bat=32.0, bat_split=160.0, bat_type=200.0, bowl=110.0, bowl_split=250.0, ridge_bowl_team=90.0,
                   ridge_sub_lhb=10.0, ridge_sub_ph=15.0, venue=600.0, venue2=1200.0, gs=10.0, rw_gs=1500.0, comp=25.0, cell=90.0,
                   ridge_io=6.0, ridge_ipw=7.0, ridge_bf=5.0, ridge_chase=9.0),
    "elo": dict(frame="old", elo=1.0),
    "elo_team100": dict(frame="old", elo=1.0, team=100.0),
    "ts100": dict(frame="old", ts=30.0, rw_ts=100.0),
    "ts300": dict(frame="old", ts=30.0, rw_ts=300.0),
    "ts1000": dict(frame="old", ts=30.0, rw_ts=1000.0),
    "elo_ts300": dict(frame="old", elo=1.0, ts=30.0, rw_ts=300.0),
}



def on_top(base, **more):
    """A variant with something added to another, starting from the other's fit."""
    return dict(VARIANTS[base], warm=base, **more)


# records outside the format (dom: their rates, dom_n: how many balls stand behind them) in place of the other format's alone (xf);
# careers older than the data (old); a floodlit Test (dn); a side in conditions like its own (own); free hits and last balls (ev)
VARIANTS["size3dom"] = {**on_top("size3", dom=2.0, dom_n=20.0), "xf": None}
VARIANTS["size3old"] = on_top("size3", old=20.0)
VARIANTS["size3night"] = on_top("size3", dn=25.0)
VARIANTS["size3own"] = on_top("size3", own=5.0)
VARIANTS["size3elo"] = on_top("size3", elo=1.0)
VARIANTS["osize1ev"] = on_top("osize1", ev=5.0)
VARIANTS["osize1old"] = on_top("osize1", old=20.0)
VARIANTS["osize1dom"] = on_top("osize1", dom=2.0, dom_n=20.0)
VARIANTS["osize2"] = on_top("osize1ev", exp_x=1000.0, ridge_bat_exp_all=100.0, ridge_bowl_exp_all=500.0, ridge_bat_age=800.0, ridge_bowl_age=400.0,
                            bat_split=200.0, bat_type=250.0, ridge_bowl_team=200.0, ridge_sub_lhb=15.0, ridge_sub_ph=22.0, venue=450.0,
                            venue2=900.0, comp=60.0, cell=150.0, ridge_io=10.0, ridge_ipw=12.0, ridge_bf=8.0, ridge_chase=15.0)
VARIANTS["osize2dom"] = on_top("osize2", dom=2.0, dom_n=20.0)
# the same without the terms for how many balls stand behind a record: those learned Cricsheet's growing coverage, not the men
VARIANTS["size3slope"] = on_top("size3", dom=5.0, dom_n=1e6)
VARIANTS["osize2slope"] = on_top("osize2", dom=5.0, dom_n=1e6)
# a last round: each part's size on held-out balls, dismissals and runs apart (wkt_<block>: the ridge on dismissals, as a multiple)
SPLITS = ("bat_pp", "bat_death", "bat_spin", "bat_early", "bat_away")
BOWL_SPLITS = ("bowl_pp", "bowl_death", "bowl_lhb", "bowl_away")
VARIANTS["size4"] = {**on_top("size3slope"), "dom_n": None, "bat": 160.0, "bat_wkt_mult": 0.17, **{f"wkt_{b}": 4.0 for b in SPLITS}, "wkt_bat_type": 3.0,
                     "ridge_bat_age": 500.0, "ridge_bat_team": 1000.0, "wkt_bowl": 2.5, **{f"wkt_{b}": 3.0 for b in BOWL_SPLITS},
                     "ridge_bat_exp_all": 30.0, "wkt_bat_exp_all": 4.0, "ridge_bowl_exp_all": 150.0, "ridge_bowl_age": 1600.0,
                     "ridge_bowl_xf": 60.0, "ridge_bowl_team": 60.0, "cell": 200.0}
VARIANTS["osize3"] = {**on_top("osize2slope"), "dom_n": None, "ev": 0.5, "bat": 28.0, "ridge_bat_exp_all": 400.0, "wkt_bat_exp_all": 0.12, "wkt_bat_team": 3.0,
                      "ridge_bowl_exp_all": 1000.0, "ridge_bowl_age": 1000.0, "wkt_bowl_age": 0.4, "ridge_bowl_team": 500.0,
                      "wkt_bowl_team": 0.2, "venue": 350.0, "venue2": 700.0, "comp": 120.0, "cell": 250.0, "ridge_io": 16.0,
                      "ridge_ipw": 20.0, "ridge_bf": 12.0, "ridge_chase": 25.0}
# one record a man, as it stands at the cut-off, on all his deliveries (now): the starting point for his rating. As it stood before
# each match, his record grew with Cricsheet's coverage while his rating stayed one number, which flattened the slopes. The "fade"
# variants are the match-day ones again on batting records that fade
VARIANTS["size3now"], VARIANTS["size3fade"] = on_top("size3", dom=5.0, now=True), on_top("size3", dom=5.0)
VARIANTS["osize2now"], VARIANTS["osize2fade"] = on_top("osize2", dom=5.0, now=True), on_top("osize2", dom=5.0)
VARIANTS["size3nowx"] = {**on_top("size3now"), "xf": None}   # the one-day record twice over (xf and dom): drop the older form
VARIANTS["osize2nowtr"], VARIANTS["size3nowtr"] = on_top("osize2now", tr=5.0), on_top("size3now", tr=5.0)
# swings shared by a match (rm), a side's batting in it (rs) and an innings (ri): sizes from the simulator's shocks, then half and twice
SWING = {"test": dict(rm=40.0, wkt_re_match=0.6, rs=40.0, wkt_re_side=0.3, ri=15.0, wkt_re_inn=10.0),
         "odi": dict(rm=30.0, wkt_re_match=3.0, ri=40.0, wkt_re_inn=2.0)}
for v, k in (("size3now", "test"), ("osize2now", "odi")):
    for tag, c in (("re", 1.0), ("rehalf", 0.5), ("retwice", 2.0)):   # the ridge times this
        VARIANTS[v + tag] = on_top(v, **{x: y * (1.0 if x.startswith("wkt_") else c) for x, y in SWING[k].items()})
# every prior a covariance across the outcomes, sized on the deliveries before 2015 (models/intl/priors.py); "men" adds the swings of
# one man's batting or bowling in an innings
VARIANTS["size3nowcov"] = on_top("size3nowre", priors="size3nowre_y2015")
VARIANTS["osize2nowcov"] = on_top("osize2nowre", priors="osize2nowre_y2015")
VARIANTS["size3nowmen"] = on_top("size3nowre", rbat=25.0, rbowl=60.0, lv=1e-4)
VARIANTS["osize2nowmen"] = on_top("osize2nowre", rbat=30.0, rbowl=70.0, lv=1e-4)
VARIANTS["size3nowmencov"] = on_top("size3nowmen", priors="size3nowmen_y2015")
VARIANTS["osize2nowmencov"] = on_top("osize2nowmen", priors="osize2nowmen_y2015")
# on the sized priors: a side in conditions like its own, and each role's straight line in time
VARIANTS["size3nowmencovown"] = on_top("size3nowmencov", own=5.0)
VARIANTS["size3nowmencovtr"] = on_top("size3nowmencov", tr=5.0)
# where the sized fit missed on its own training balls: wickets down by themselves, number elevens (a role of their own from here on),
# the balls after a wicket, who is in with whom in the lower order, the last overs of a day, and in ODIs the field restrictions of
# earlier years
CREASE = dict(since=50.0, pair=50.0, farm=50.0)
VARIANTS["size3crease"] = on_top("size3nowmen", own=5.0, wk=100.0, stumps=200.0, **CREASE)
VARIANTS["osize2crease"] = on_top("osize2nowmen", rules=10.0, **CREASE)
VARIANTS["size3creasecov"], VARIANTS["osize2creasecov"] = on_top("size3crease", priors="size3crease_y2015"), on_top("osize2crease", priors="osize2crease_y2015")
# each role's slow change, a straight line in time
VARIANTS["size4tr"], VARIANTS["osize3tr"], VARIANTS["osize2tr"] = on_top("size4", tr=5.0), on_top("osize3", tr=5.0), on_top("osize2slope", tr=5.0)
for v, h in (("size4", (9.0, 20.0)), ("osize3", (6.0, 13.0))):   # and the memory again, now that the ridges have moved
    for x in h:
        VARIANTS[f"{v}h{x:.0f}"] = on_top(v, half_life=x)


# %% data
def settings(key, name):
    """(half-life, penalties) of a variant."""
    hl, lam = BASE[key]
    if lam is None:
        h = json.loads((config.STATIC / f"hyper_{key}.json").read_text())
        hl, lam = h["half_life"], h["lam"]
    v = dict(VARIANTS[name])
    for k in ("frame", "warm", "now", "priors"):
        v.pop(k, None)
    hl = v.pop("half_life", hl)
    lam = {k: x for k, x in {**lam, **v}.items() if x is not None}
    return hl, lam


def elo_columns(f, key, cut):
    """elo_bat and elo_bowl per row of f: the side's rating before the match, or as it stood at the cut-off for a match on or
    after it, minus 1500, over 400."""
    from models.intl.backtest import elo
    s = elo_blend.SETTINGS[key]
    m = elo.matches(folds.LIVE / key / "matches.parquet")
    m = m[m["date"] < cut].reset_index(drop=True)
    ra, rb = elo_blend.history(m, **s)
    at = {**{(i, t): r for i, t, r in zip(m["match_id"], m["A"], ra)}, **{(i, t): r for i, t, r in zip(m["match_id"], m["B"], rb)}}
    end = elo_blend.ratings(m, **s)
    first = lambda t: elo_blend.START.get(t, 1500.0 if t in FULL_MEMBERS else s["other"])
    mid, late = f["match_id"].astype(str), (f["date"] >= cut).to_numpy()
    out = {}
    for side in ("bat", "bowl"):
        t = f[side + "_team"].astype(str)
        u = pd.DataFrame({"m": mid, "t": t, "late": late}).drop_duplicates()
        # a match without a result in m (no result, or a tie-break) falls back on the side's rating at the cut-off
        val = [end.get(b, first(b)) if l else at.get((a, b), end.get(b, first(b))) for a, b, l in zip(u["m"], u["t"], u["late"])]
        look = pd.Series(val, index=pd.MultiIndex.from_frame(u[["m", "t"]]))
        out[f"elo_{side}"] = (look.reindex(pd.MultiIndex.from_arrays([mid, t])).to_numpy() - 1500.0) / 400.0
    return out


def old_roles(b, cuts):
    """Roles as the model had them until 22 December 2026: means over a whole career, a bowler's with the match itself in it, and
    positions 7.5 to 9.5 in one role."""
    first = b.drop_duplicates(["match_id", "inn", "batter"])[["match_id", "inn", "batter", "bat_pos"]].copy()
    first["m"] = first.groupby("batter")["bat_pos"].transform(lambda s: s.expanding().mean())
    pos = b[["match_id", "inn", "batter"]].merge(first, on=["match_id", "inn", "batter"], how="left")["m"]
    pm = b[b["legal"]].groupby(["bowler", "match_id"], sort=False).size().rename("n").reset_index()
    pm["opm"] = pm.groupby("bowler")["n"].transform(lambda s: s.expanding().mean()) / 6.0
    lvl = np.select([pm["opm"] < cuts[0], pm["opm"] < cuts[1]], [0, 1], 2)
    j = b[["bowler", "match_id"]].merge(pm.assign(lvl=lvl), on=["bowler", "match_id"], how="left")
    tail = config.ROLES_BAT.index("tail")
    return {"role_bat_row": np.select([pos <= 2.5, pos <= 4.5, pos <= 7.5, pos <= 9.5], [0, 1, 2, 3], tail).astype(np.int8),
            "role_bowl_row": (b["bowl_spin"].to_numpy().astype(int) * 3 + j["lvl"].fillna(0).to_numpy().astype(int)).astype(np.int8)}


def known_roles(b, cuts, which):
    """Roles as a forecast would have them: from the matches before this one. For the old model, number nine is the lower order and
    number eleven the tail."""
    from models.intl import prep
    r = {**prep.bat_roles(b), **prep.bowl_roles(b, cuts)}
    if which == "old":
        for new, old in (("nine", "lower"), ("eleven", "tail")):
            i = config.ROLES_BAT.index
            r["role_bat_row"] = np.where(r["role_bat_row"] == i(new), i(old), r["role_bat_row"]).astype(np.int8)
    return r


def frame(key, which="new"):
    """The deliveries with the roles of `which` ("old" or "new")."""
    from models.intl import prep
    f = pd.read_parquet(folds.LIVE / key / "frame.parquet")
    f = f[~f["reduced"]].reset_index(drop=True)
    cuts = config.FORMATS[key].role_overs
    f = f.assign(**(old_roles(f, cuts) if which == "old" else {**prep.bat_roles(f), **prep.bowl_roles(f, cuts)}))
    f = f.assign(**prep.crease(f))
    if "night" not in f:
        f["night"] = f["match_id"].astype(str).isin(prep.night_matches(f.drop_duplicates("match_id"))).to_numpy()
    return f


# %% fit and score
def seen_at(key, name, fold, f=None):
    """(every delivery to the end of a fold's window, as a forecast at the cut-off knows the men; half-life; penalties)."""
    f = frame(key, VARIANTS[name].get("frame", "new")) if f is None else f
    hl, lam = settings(key, name)
    cut, end = folds.window(fold)
    f = fold_rows(f[f["date"] < end], key, fold)
    if VARIANTS[name].get("now"):
        f = records.frozen(f, records.load(folds.LIVE / key), key, cut)
    return (f.assign(**elo_columns(f, key, cut)) if "elo" in lam else f), hl, lam


def training(key, name, fold):
    """What sizes.py needs of a fold: (deliveries before the cut-off, their weights, labels, half-life, penalties, a saved fit's
    coefficients and its blocks, if there is one)."""
    from models.intl.fit import fit_idx, weights
    f, hl, lam = seen_at(key, name, fold)
    f = f[f["date"] < folds.cut_of(fold)]
    ref = f["date"].max()
    w = weights(f["date"], ref, hl)
    v = name
    while source(key, v, fold) is None and v != "base":     # down the line of variants this one was made from
        v = VARIANTS[v].get("warm", "base")
    p = source(key, v, fold)
    m = pickle.loads(p.read_bytes()) if p else {}
    return f[w > 0.01].reset_index(drop=True), w[w > 0.01], fit_idx(f, lam, ref), hl, lam, m.get("W"), m.get("blocks")


def fit(key, name, fold, f=None, warm=None, maxiter=300, tol=1e-7, force=False):
    """Fit a variant on a fold and score its held-out balls. Writes model.pkl and heldout.parquet (one row per innings) under
    lab_<format>_<variant>/<fold>."""
    from models.intl.backtest.warm import warm_start
    from models.intl.fit import RANDOM, RWFitter, build_design, fit_idx, map_env, predict_eta, probs_from_eta, weights
    from models.ipl.fit import scaled_lbfgs
    out = folds.fold_dir(f"lab_{key}_{name}", fold)
    if (out / "heldout.parquet").exists() and not force:
        return pd.read_parquet(out / "heldout.parquet")
    out.mkdir(parents=True, exist_ok=True)
    f, hl, lam = seen_at(key, name, fold, f)
    fmt, cut = config.FORMATS[key], folds.cut_of(fold)
    train, test = f[f["date"] < cut], held_out_rows(f, cut, key, name)
    ref = train["date"].max()
    idx = fit_idx(train, lam, ref)
    w = weights(train["date"], ref, hl)
    keep = w > 0.01
    fk = train[keep].reset_index(drop=True)
    D, X = build_design(fk, idx, fmt, lam)
    pri = VARIANTS[name].get("priors")   # {part: covariance} sized by models/intl/priors.py; whole matrices in place of the ridges
    starts = [(f"{v}:{p}", source(key, v, p)) for v, p in ((warm or VARIANTS[name].get("warm", "base"), fold), ("base", fold))]
    own = [(f"{name}:{p}", source(key, name, p)) for p in before(fold)]
    if pri:      # there are swings to start from as well: the fit that sized these priors has them, or the variant's own earlier folds
        from models.intl.priors import PriorFitter
        at = folds.BASE / f"priors_{key}_{pri}.json"
        starts = [(f"sizes:{fold}", at.with_suffix(".pkl"))] * pri.endswith("_" + fold) + own + starts
        pri = json.loads(at.read_text())
        fitr = PriorFitter(X, fk["y"].to_numpy(), w[keep], D, lam, pri)
    else:
        fitr, starts = RWFitter(X, fk["y"].to_numpy(), w[keep], D, lam), starts + own
    W0, src = None, None
    for src_, p in starts:
        if p is not None and p.exists():
            prev = pickle.loads(p.read_bytes())
            W0, _ = warm_start(prev["W"], prev["blocks"], D.blocks, D.p)
            src = src_
            break
    t = time.time()
    if pri:
        fitr.fit(W0, maxiter, tol)
    else:
        fitr.W, fitr.res = scaled_lbfgs(fitr, W0, D.p, maxiter if W0 is not None else 800, tol)
    model = dict(W=fitr.W, sd=1.0 / np.sqrt(fitr.hessian_diag()), blocks=D.blocks, p=D.p, half_life=hl, lam=lam, priors=pri, ref_date=str(ref.date()),
                 idx=idx, iters=int(fitr.res.nit), loss=float(fitr.res.fun), n=int(fitr.n), fmt=key, secs=time.time() - t, warm_from=src,
                 given=getattr(fitr, "given", None))
    (out / "model.pkl").write_bytes(pickle.dumps(model))
    W = fitr.W.copy()
    for b in RANDOM:
        if b in D.blocks:
            W[D.blocks[b][0]:D.blocks[b][0] + len(D.blocks[b][1])] = 0.0
    r = save(held_out(test, map_env(fk, test), idx, fmt, lam, W, build_design, predict_eta, probs_from_eta), out, fold)
    print(f"{key} {name}/{fold}: n={fitr.n:,} p={D.p:,} iters={fitr.res.nit} {time.time() - t:.0f}s from {src}; held-out loss {r['loss'].sum() / r['balls'].sum():.5f}",
          flush=True)
    return r


def fold_rows(f, key, fold):
    """The deliveries as a walk-forward fold sees them: how many overs a Test has room for is read off the fold's own matches (the
    tuning folds keep the table of all Tests, so that variants fitted before and after 22 December 2026 stay comparable)."""
    if key != "test" or fold not in folds.CUTS:
        return f
    from models.intl import prep
    m = pd.read_parquet(folds.LIVE / key / "matches.parquet")
    return f.assign(**prep.time_left(f, m, prep.overs_available(m[m["date"] < folds.cut_of(fold)])))


def held_out_rows(f, cut, key, name):
    """The deliveries from the cut-off on, each man in the role his matches before that one gave him. Until 22 December 2026 the
    old roles were scored as they stood in the frame, with the overs of the match itself in them."""
    test = f[f["date"] >= cut]
    r = known_roles(f, config.FORMATS[key].role_overs, VARIANTS[name].get("frame", "new"))
    late = (f["date"] >= cut).to_numpy()
    test = test.assign(**{c: v[late] for c, v in r.items()})
    if "dom" in settings(key, name)[1]:   # records outside the format, as they stood at the cut-off
        test = records.frozen(test, records.load(folds.LIVE / key), key, cut)
    return test.reset_index(drop=True)


def save(r, out, fold):
    """Held-out deliveries to balls.parquet and their sums by innings to heldout.parquet, which is returned."""
    r.assign(fold=fold).to_parquet(out / "balls.parquet", index=False)
    r = r[["match_id", "date", "inn", "bat", "bowl", "balls", "loss", "x_runs", "runs", "x_wkts", "wkts"]]
    r = r.groupby(["match_id", "date", "inn", "bat", "bowl"], as_index=False).sum()
    r["fold"] = fold
    r.to_parquet(out / "heldout.parquet", index=False)
    return r


def rescore(key, name, fold, f):
    """Score a saved fit again, after a change to how held-out balls are priced."""
    from models.intl.fit import build_design, map_env, predict_eta, probs_from_eta, weights
    out = folds.fold_dir(f"lab_{key}_{name}", fold)
    m = pickle.loads((out / "model.pkl").read_bytes())
    cut, end = folds.window(fold)
    f = fold_rows(f[f["date"] < end], key, fold)
    if VARIANTS[name].get("now"):
        f = records.frozen(f, records.load(folds.LIVE / key), key, cut)
    train, test = f[f["date"] < cut], held_out_rows(f, cut, key, name)
    fk = train[weights(train["date"], train["date"].max(), m["half_life"]) > 0.01].reset_index(drop=True)
    r = save(held_out(test, map_env(fk, test), m["idx"], config.FORMATS[key], m["lam"], m["W"], build_design, predict_eta, probs_from_eta,
                      m["blocks"]), out, fold)
    print(f"{key} {name}/{fold}: scored again; held-out loss {r['loss'].sum() / r['balls'].sum():.5f}", flush=True)
    return r


def before(fold):
    """Earlier folds, latest first."""
    c = folds.cut_of(fold)
    return sorted((x for x in {**folds.TUNE, **folds.CUTS} if folds.cut_of(x) < c), key=folds.cut_of, reverse=True)


def source(key, name, fold):
    """A saved fit to start from: the lab's own, or the walk-forward build's for the unchanged model."""
    p = folds.fold_dir(f"lab_{key}_{name}", fold) / "model.pkl"
    if p.exists():
        return p
    q = folds.fold_dir({"odi": odi.VARIANT, "test": "baseline"}[key], fold) / "model.pkl"
    return q if name == "base" and q.exists() else None


def held_out(raw, mapped, idx, fmt, lam, W, build_design, predict_eta, probs_from_eta, blocks=None):
    """One row per held-out delivery: its log loss, expected and actual runs off the bat and wickets, and what groups it."""
    D, X = build_design(mapped, idx, fmt, lam)
    if blocks is not None and {k: v[:2] for k, v in D.blocks.items()} != {k: v[:2] for k, v in blocks.items()}:
        raise ValueError("this fit was saved with other blocks than the code now makes: fit it again")
    P = probs_from_eta(predict_eta(X, W))
    y = raw["y"].to_numpy()
    r = np.array([RUNS.get(c, 0) for c in CLASSES], float)
    wk = np.array([c in ("wicket", "runout") for c in CLASSES], float)
    d = pd.DataFrame({"match_id": raw["match_id"].astype(str), "date": raw["date"], "inn": raw["inn"], "bat": raw["bat_team"].astype(str),
                      "bowl": raw["bowl_team"].astype(str), "balls": 1, "loss": -np.log(np.clip(P[np.arange(len(y)), y], 1e-12, 1)),
                      "x_runs": P @ r, "runs": r[y], "x_wkts": P @ wk, "wkts": wk[y]})
    keep = ["batter", "bowler", "bat_pos", "bat_pos_mean", "phase", "exp_bat_row", "exp_bowl_row", "bowl_spin", "night", "bat_home", "bowl_home", "country"]
    return d.assign(**{c: raw[c].to_numpy() for c in keep if c in raw})


# %% tables
def table(key, names, fl, old="base"):
    """Each variant minus `old`, clustered by match: log loss per 1,000 balls, and the squared error of an innings' runs and
    wickets, overall and by how many full members play. The loss decides. The squared errors do not compare fits: what an innings was
    expected to bring is added up ball by ball along the way it went, so a rate that rises after every wicket ends nearer to the count
    whether or not it is right (with right rates, the squared error in wickets is about the wickets that fell, 7 in an ODI innings)."""
    def load(n):
        d = pd.concat([pd.read_parquet(folds.fold_dir(f"lab_{key}_{n}", f) / "heldout.parquet") for f in fl])
        d["k"] = d["bat"].isin(FULL_MEMBERS).astype(int) + d["bowl"].isin(FULL_MEMBERS)
        d["se_runs"], d["se_wkts"] = (d["runs"] - d["x_runs"]) ** 2, (d["wkts"] - d["x_wkts"]) ** 2
        return d.set_index(["match_id", "inn"]).sort_index()
    B, rows = load(old), []
    for n in names:
        V = load(n)
        assert (V.index == B.index).all()
        for g, k in (("all", None), ("two full", 2), ("one each", 1), ("two assoc", 0)):
            q = np.ones(len(B), bool) if k is None else (B["k"] == k).to_numpy()
            if not q.any():
                continue
            v, b = V[q], B[q]
            row = dict(variant=n, sides=g, matches=b.index.get_level_values(0).nunique(), loss=1000 * v["loss"].sum() / v["balls"].sum())
            for c, s in (("loss", 1000.0), ("se_runs", 1.0), ("se_wkts", 1.0)):
                dm = (v[c] - b[c]).groupby(level=0).sum()
                den = b["balls"].groupby(level=0).sum() if c == "loss" else b["balls"].groupby(level=0).size()
                est = dm.sum() / den.sum()
                e = dm - est * den
                row[f"d_{c}"], row[f"z_{c}"] = s * est, est / (np.sqrt((e ** 2).sum() * len(e) / (len(e) - 1)) / den.sum()) if n != old else 0.0
            rows.append(row)
    return pd.DataFrame(rows)


# %% run
def main(argv):
    key = argv[0]
    if argv[1] == "table":
        i = argv.index("--")
        print(table(key, argv[2:i], argv[i + 1:]).round(3).to_string(index=False))
        return
    f, kind = None, None
    again = argv[1] == "score"
    argv = argv[1:] if again else argv
    for name in argv[1].split(","):
        if VARIANTS[name].get("frame", "new") != kind:
            kind = VARIANTS[name].get("frame", "new")
            f = frame(key, kind)
        for fold in argv[2:]:
            (rescore if again else fit)(key, name, fold, f)


if __name__ == "__main__":
    main(sys.argv[1:])
