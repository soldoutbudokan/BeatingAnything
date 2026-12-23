"""Match-level walk-forward for the ODI model: the Test harness's folds, cache, Elo, runner and scoring, with the
ODI fit, ratings, simulation jobs and price table.

    python -m models.intl.backtest.odi fit [FOLD ...] [--variant odi_base] [--warm prev|none|VARIANT:FOLD] [--maxiter 600]
    python -m models.intl.backtest.odi rate VARIANT [FOLD ...] --from odi_base --fmt '{"sub_unrated": true}'
    python -m models.intl.backtest.odi sim [FOLD ...] [--variant odi_base] [--name base] [--n 10000] [--plans projected]
                                                      [--shocks heldout]
    python -m models.intl.backtest.odi elo [FOLD ...]
    python -m models.intl.backtest.odi report [FOLD ...] [--variant odi_base] [--also odi_sub,odi_base:shock] [--out DIR]

A fold is fitted on deliveries before its cut-off (folds.CUTS) and scores the ODIs of the six months after it. Its
files live beside the Test folds: data/processed/intl/backtest/<variant>/<fold>/ (links to the fold's sliced ODI
data, model.pkl, ratings.pkl, sim_params.json, meta.json, sim_<name>.parquet) and elo_odi.parquet.

Each held-out ODI is simulated with the XIs that played, in the order they batted, and each bowler's overs by phase
in that match scaled to 50 (a live forecast has none of these); pre-toss, and with the real side batting first.
--plans projected gives each side the live build's plan and batting order instead, from its earlier matches. --shocks heldout
sizes the simulator's shocks on the other folds' held-out innings (all eight folds have to be fitted).
The forecast scored is P(A) + P(tie) / 2 against 1, 0 or 0.5. Side A is the home side, else Cricsheet's first.
Declared in reports/cricket-odi-walkforward-declaration-2026-12-21.md.
"""
# %% imports
import argparse
import dataclasses
import json
import pickle
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl import config, records
from models.intl.backtest import elo as elo_mod
from models.intl.backtest import folds, scoring, simulate
from models.intl.team import NEW_OVERS, integer_plan, usual_plan

VARIANT = "odi_base"
# the adopted ODI settings (static/hyper_odi.json, December 2026), pinned so a later change to that file cannot
# silently change what the cached folds mean
HALF_LIFE = 9.0
LAM = dict(l0=1.0, cov=2.0, cell=30.0, comp=5.0, cs=200.0, rw=3000, gs=20.0, venue=1000, venue2=2000, bat=40.0,
           bat_split=100.0, bat_type=150.0, bowl=100.0, bowl_split=100.0, team=30, sit=3.0)
# December 2026's second model (reports/cricket-fresh-eyes-declaration-2026-12-22.md, part D): every prior sized by marginal likelihood
# (static/priors_odi.json, on deliveries before 2019), the terms it has, and what its ratings do with men who have no record
TERMS = ("l0", "lv", "cov", "cell", "comp", "cs", "rw", "gs", "venue", "venue2", "bat", "bat_split", "bat_type", "bowl", "bowl_split", "team",
         "sit", "exp_x", "dom", "ev", "rules", "since", "pair", "farm", "had", "mark", "fresh", "spin_ov", "gs_ov", "rm", "ri", "rsh", "rbat", "rbowl",
         "rsp")
SPECS = {VARIANT: dict(half_life=HALF_LIFE, lam=LAM, fmt={}),
         "odi_sized": dict(half_life=9.0, lam=config.sized(TERMS, "odi", short_overs=5), fmt={"debut_prior": "both", "sub_unrated": True, "captain": True})}
POOL_MONTHS, REF_MONTHS = 48, 46     # rated pool and reference deliveries behind the cut-off, as in the live ODI build
N_SIMS = 10000
MATCHES = folds.LIVE / "odi" / "matches.parquet"
PRICES = config.ROOT / "data" / "markets" / "odi" / "prices.csv.gz"
OUT = config.ROOT / "data" / "backtest" / "odi"
ELO_GRID0 = dict(K=(8, 12, 16, 20, 24, 28, 32), H=(20, 40, 60, 80, 100), decay=(0.0, 0.05, 0.1))   # the 20 December grid
ELO_GRID = dict(K=(8, 12, 16, 20, 24, 28, 32, 40, 48), H=(20, 40, 60, 80, 100), decay=(0.0, 0.05, 0.1),
                assoc=(1500.0, 1250.0, 1000.0, 750.0))     # assoc: the first rating of a side that is not a full member
ELO_START = "2008-01-01"
STATES = ("h24", "pre_news", "post_toss", "post_toss_any")
TOSS_FRESH = 20.0     # minutes: a price 10 minutes before the start was made after the toss (30 before) only if younger
QS = simulate.QS


# %% fold records and files
def spec_of(variant):
    """The fit settings of a variant: its own, or the first model's for one that only rates or simulates that model's fits."""
    return SPECS.get(variant, SPECS[VARIANT])


def fingerprint(variant=VARIANT):
    s = spec_of(variant)
    more = {"fmt": s["fmt"]} if s["fmt"] else {}
    return json.dumps({"half_life": s["half_life"], "lam": s["lam"], "pool_months": POOL_MONTHS, "ref_months": REF_MONTHS, **more}, sort_keys=True)


def formats(variant, fold, base=None, fmt_over=None):
    """ODI and Test format records pointed at a fold: the ODI record reads and writes the variant's fold directory,
    the Test record only reads the fold's sliced Test data (the other-format prior)."""
    c = folds.cut_of(fold)
    d = folds.fold_dir(variant, fold, base)
    odi = dataclasses.replace(config.ODI, proc_dir=str(d), export_dir=str(d),
                              pool_since=str((c - pd.DateOffset(months=POOL_MONTHS)).date()),
                              ref_since=str((c - pd.DateOffset(months=REF_MONTHS)).date()), **{"debut_prior": "", "sub_unrated": False, "captain": False, **spec_of(variant)["fmt"], **(fmt_over or {})})
    test = dataclasses.replace(config.TEST, proc_dir=str(folds.data_dir(fold, "test", base)), export_dir=str(d / "test"))
    return {"odi": odi, "test": test}


def link_data(variant, fold, base=None):
    """The variant's fold directory with links to the fold's sliced ODI data."""
    out = folds.fold_dir(variant, fold, base)
    out.mkdir(parents=True, exist_ok=True)
    folds.slice_data(fold, base)
    src = folds.data_dir(fold, "odi", base)
    for name in (*folds.DATA_FILES, *folds.COPY_FILES, records.NAME):
        p = out / name
        if not p.exists() and (src / name).exists():
            p.symlink_to(src / name)
    return out


def previous(fold, order=None):
    """The fold before this one in time, or None."""
    order = order or sorted(folds.CUTS, key=folds.CUTS.get)
    k = order.index(fold)
    return order[k - 1] if k else None


# %% fit and ratings
def fit_fold(fold, variant=VARIANT, warm="prev", maxiter=600, tol=1e-9, base=None, force=False):
    """Fit the ODI model on deliveries before the fold's cut-off, then build its ratings and simulator parameters.
    warm: "prev" (this variant's fit of the fold before, if there is one), None, or "variant:fold"."""
    from models.intl.backtest.fitting import run_fit
    from models.intl.backtest.warm import warm_start_from
    from models.intl.fit import build_design, fit_idx, forecast_part, known_at, load, make_fitter, saved, weights
    out = link_data(variant, fold, base)
    HL, meta_p = spec_of(variant)["half_life"], out / "meta.json"
    if meta_p.exists() and (out / "sim_params.json").exists() and not force:
        meta = json.loads(meta_p.read_text())
        if meta.get("fingerprint") != fingerprint(variant):
            raise RuntimeError(f"{variant}/{fold} is cached with different settings")
        return meta
    fm = formats(variant, fold, base)
    with folds.using(fm):
        fmt = fm["odi"]
        f = load("odi")
        assert f["date"].max() < folds.cut_of(fold), "fold data reaches past the cut-off"
        lam = dict(spec_of(variant)["lam"])
        f = known_at(f, fmt, lam, folds.cut_of(fold))
        ref = f["date"].max()
        idx = fit_idx(f, lam, ref)
        w = weights(f["date"], ref, HL)
        keep = w > 0.01
        fk = f[keep].reset_index(drop=True)
        D, X = build_design(fk, idx, fmt, lam)
        fitr = make_fitter(X, fk["y"].to_numpy(), w[keep], D, lam)
        print(f"[{variant}/{fold}] design n={fitr.n:,} p={D.p:,} H={HL}", flush=True)
        W0, src, n_mapped = None, None, 0
        if warm == "prev":
            pf = previous(fold)
            warm = f"{variant}:{pf}" if pf and (folds.fold_dir(variant, pf, base) / "model.pkl").exists() else None
        if warm:
            wv, wf = warm.split(":")
            with open(folds.fold_dir(wv, wf, base) / "model.pkl", "rb") as fh:
                W0, n_mapped = warm_start_from(pickle.load(fh), D)
            src = warm
        hist, secs = run_fit(fitr, W0, maxiter, tol)
        sd = 1.0 / np.sqrt(fitr.hessian_diag())
        m = dict(W=fitr.W, sd=sd, blocks=D.blocks, p=D.p, half_life=HL, lam=lam, ref_date=str(ref.date()), known=str(folds.cut_of(fold).date()),
                 iters=int(fitr.res.nit), loss=float(fitr.res.fun), n=int(fitr.n), idx=idx, fmt="odi", secs=secs,
                 **saved(fitr, fk), warm_from=src, n_warm=n_mapped, history=hist)
        tmp = out / "model.pkl.tmp"
        with open(tmp, "wb") as fh:
            pickle.dump(forecast_part(m), fh)
        tmp.replace(out / "model.pkl")
        print(f"[{variant}/{fold}] fit iters={m['iters']} loss={m['loss']:.1f} {secs:.0f}s warm={src} ({n_mapped:,}/{D.p:,} columns)",
              flush=True)
        from models.intl import ratings
        ratings.main("odi")
    meta = dict(variant=variant, fold=fold, cut=str(folds.cut_of(fold).date()), fingerprint=fingerprint(variant), iters=m["iters"],
                loss=m["loss"], secs=secs, warm_from=src, ref_date=m["ref_date"], message=str(getattr(fitr.res, "message", "")))
    meta_p.write_text(json.dumps(meta, indent=1, default=str))
    return meta


def rate_fold(variant, fold, fit_from=VARIANT, fmt_over=None, base=None, force=False):
    """A variant that reuses another variant's fit of the fold and rebuilds only the ratings and simulator parameters
    with other format settings (e.g. sub_unrated)."""
    src = folds.fold_dir(fit_from, fold, base)
    if not (src / "model.pkl").exists():
        raise RuntimeError(f"{fit_from}/{fold} has no fit to rate")
    out = link_data(variant, fold, base)
    meta_p = out / "meta.json"
    if meta_p.exists() and (out / "sim_params.json").exists() and not force:
        return json.loads(meta_p.read_text())
    p = out / "model.pkl"
    if p.is_symlink() or p.exists():
        p.unlink()
    p.symlink_to((src / "model.pkl").resolve())
    if fmt_over and fmt_over.get("shock_file"):
        raise ValueError("a backtest fold cannot read a static shock file")
    t = time.time()
    with folds.using(formats(variant, fold, base, fmt_over)):
        from models.intl import ratings
        ratings.main("odi")
    meta = dict(variant=variant, fold=fold, cut=str(folds.cut_of(fold).date()), fingerprint=fingerprint(), fit_from=fit_from,
                fmt=fmt_over or {}, secs=time.time() - t)
    meta_p.write_text(json.dumps(meta, indent=1, default=str))
    return meta


# %% simulation jobs
def usual_overs(f, last=10):
    """{bowler: [powerplay, middle, death] mean overs per match over his last `last` matches} from deliveries (a
    fold's, so before its cut-off): the top-up for a side that used fewer than five bowlers."""
    lg = f[f["legal"]]
    g = lg.groupby(["bowler", "match_id", "phase"], observed=True).size().unstack("phase", fill_value=0)
    g = g.reindex(columns=[0, 1, 2], fill_value=0) / 6.0
    first = lg.groupby("match_id")["date"].first()
    g = g.assign(_d=first.reindex(g.index.get_level_values("match_id")).to_numpy()).sort_values("_d")
    return {b: x[[0, 1, 2]].tail(last).mean().tolist() for b, x in g.groupby(level="bowler", observed=True)}


def bowling_plan(q, xi, usual=None, min_bowlers=5):
    """Whole overs per phase for a 50-over innings from the overs each bowler bowled in the match (q: {id: [pp, mid,
    death]}), scaled so the side's overs sum to 50. A side that used fewer than `min_bowlers` is topped up with the
    XI members who usually bowl most (usual: {id: overs by phase before the cut-off})."""
    q = {p: [float(x) for x in v] for p, v in q.items() if p in xi and sum(v) > 0}
    tot = sum(sum(v) for v in q.values())
    if tot > 0:
        q = {p: [x * 50.0 / tot for x in v] for p, v in q.items()}
    if len(q) < min_bowlers and usual:
        spare = sorted((p for p in xi if p not in q and sum(usual.get(p, (0, 0, 0))) >= 1.0), key=lambda p: -sum(usual[p]))
        for p in spare[:min_bowlers - len(q)]:
            q[p] = list(usual[p])
    return integer_plan(q) if q else []


def projected_plan(xi, usage, bowled, whole=True):
    """The live build's rule (schedule.plan_from_usage): usual overs by phase over the side's matches before the cut-off
    (usage: {id: overs}), the eight who bowl most, whole overs that fill fifty, or (whole=False: the simulator's captain chooses) as
    they are. bowled: who bowled in the match, read only to tell that an XI member with no record is a bowler. Empty with fewer
    than five bowlers."""
    q = {p: list(usage[p]) for p in xi if usage.get(p) and sum(usage[p]) >= 0.3}
    q.update({p: list(NEW_OVERS) for p in xi if p in bowled and not usage.get(p)})
    top = sorted(q, key=lambda p: -sum(q[p]))[:8]
    if len(top) < 5:
        return []
    return integer_plan({p: q[p] for p in top}) if whole else usual_plan({p: q[p] for p in top})


def fold_usage(fold, variant=VARIANT, base=None):
    """{side: {id: usual overs by phase}} as the live build would have had them at the fold's cut-off."""
    from models.intl import team
    with folds.using(formats(variant, fold, base)):
        return {t: {s["id"]: s["usage"] for s in d["squad"] if s["usage"]} for t, d in team.build("odi").items()}


def held_out(lo, hi, proc=None):
    """Live ODIs in [lo, hi) with a winner or a tie (rain-shortened ones included), their deliveries and styles."""
    proc = Path(proc or folds.LIVE / "odi")
    m = pd.read_parquet(proc / "matches.parquet")
    m = m[(m["date"] >= lo) & (m["date"] < hi) & m["result"].isin(["win", "tie"])].sort_values(["date", "match_id"])
    f = pd.read_parquet(proc / "frame.parquet", columns=["match_id", "date", "inn", "bat_team", "bowl_team", "batter", "bowler",
                                                         "bat_pos", "phase", "legal"])
    return m, f[f["match_id"].isin(m["match_id"])], pd.read_parquet(proc / "styles.parquet")


def build_jobs(sp, m, f, styles, fold, n=N_SIMS, usual=None, usage=None, own=None, slots=None):
    """Simulation jobs (pre-toss and toss-known) and one row of facts per match. usage (fold_usage): plan each side's
    overs from before the cut-off instead of the overs it bowled in the match. slots (simulate.Slots): batting orders from earlier matches; None: the
    match's own. own: the fold's newcomers.json."""
    spin = styles["bowl_group"].eq("spin").to_dict()
    known = simulate.facts(styles, own)
    order_of = {k: g.sort_values(["inn", "bat_pos"])["batter"].tolist()
                for k, g in f.drop_duplicates(["match_id", "bat_team", "batter"]).groupby(["match_id", "bat_team"], observed=True)}
    lg = f[f["legal"]]
    use = lg.groupby(["match_id", "bowl_team", "bowler", "phase"], observed=True).size().rename("b").reset_index()
    use["bowl_team"] = use["bowl_team"].astype(str)
    jobs, rows = [], []
    for r in m.itertuples():
        inns, players = json.loads(r.innings), json.loads(r.players)
        if len(inns) < 2 or any(len(players.get(t, [])) < 11 for t in (r.team1, r.team2)):
            continue
        a, b = (r.team2, r.team1) if r.team2 == r.country else (r.team1, r.team2)   # home side is A
        spec, unk, projected = {}, 0, 0
        for t in (a, b):
            seen = order_of.get((r.match_id, t), [])
            order = seen + [p for p in players[t] if p not in seen]
            u = use[(use["match_id"] == r.match_id) & (use["bowl_team"] == t)]
            bowled = set(u["bowler"])
            while len(order) > 11:      # a substitute's name is on the sheet too: leave out who neither batted nor bowled
                spare = [p for p in order if p not in bowled and p not in seen] or [p for p in order if p not in bowled] or order
                order.remove(spare[-1])
            order = slots.order(t, r.date, order) if slots else order
            q = {}
            for bw, g in u.groupby("bowler", observed=True):
                v = [0.0, 0.0, 0.0]
                for ph, bb in zip(g["phase"], g["b"]):
                    v[int(ph)] = bb / 6.0
                q[bw] = v
            plan = projected_plan(order, usage.get(t, {}), bowled, "captain" not in sp) if usage is not None else []
            projected += bool(plan)
            plan = plan or bowling_plan(q, order, usual)
            if len(plan) < 2:
                spec = None
                break
            overs = {x["id"]: x["pp"] + x["mid"] + x["death"] for x in plan}
            roles = {}
            for k, p in enumerate(order):
                if p not in sp["batters"] or (p in overs and p not in sp["bowlers"]):
                    o = overs.get(p, 0)
                    grp = "spin" if spin.get(p, False) else "pace"
                    roles[p] = {"bat": config.BAT_SLOT_ROLE[k], "bowl": f"{grp}_{'front' if o >= 7 else ('reg' if o >= 3 else 'part')}", **known(p)}
                    unk += 1
            spec[t] = {"name": t, "order": order, "plan": plan, "roles": roles}
        if not spec:
            continue
        home = "A" if a == r.country else None
        first = "A" if inns[0]["team"] == a else "B"
        opts = {"venue": r.venue if r.venue in sp["venues"] else None, "country": r.country if r.country in sp["env"] else "_default",
                "home": home, "batFirst": None}
        mid = str(r.match_id)
        jobs.append({"id": mid, "A": spec[a], "B": spec[b], "n": n, "seed": 17 + len(jobs), "opts": opts})
        jobs.append({"id": mid + "|toss", "A": spec[a], "B": spec[b], "n": n, "seed": 9017 + len(jobs), "opts": dict(opts, batFirst=first)})
        res = "tie" if r.result == "tie" else ("A" if r.winner == a else "B")
        rows.append({"match_id": mid, "date": r.date, "A": a, "B": b, "team1": r.team1, "team2": r.team2, "country": r.country,
                     "venue": r.venue, "event": getattr(r, "event", ""), "season": getattr(r, "season", ""), "home": home,
                     "first": first, "res": res, "y": outcome(res), "reduced": bool(r.reduced), "unrated": unk, "fold": fold,
                     "projected": projected,
                     "known_teams": int(a in sp["team_prior"]) + int(b in sp["team_prior"]),
                     "t1": float(inns[0]["runs"]), "t1_full": bool(inns[0].get("legal", 0) >= 300 or inns[0].get("wkts", 0) >= 10)})
    return jobs, pd.DataFrame(rows)


def collect(rows, res):
    """Add the simulated summaries to the match rows: p_* pre-toss, q_* toss-known, and the first-innings total of
    the side that batted first (from the toss-known run)."""
    for suffix, pre in (("", "p"), ("|toss", "q")):
        for k in ("A", "B", "tie"):
            rows[f"{pre}_{k}"] = [res[i + suffix]["summary"][f"p_{k}"] for i in rows["match_id"]]
    s = [res[i + "|toss"]["summary"][fs] for i, fs in zip(rows["match_id"], rows["first"])]
    rows["x_t1"] = [x["t1_mean"] for x in s]
    rows["sd_t1"] = [x["t1_sd"] for x in s]
    for j, q in enumerate(QS):
        rows[f"q{q:02d}_t1"] = [x["t1_q"][j] for x in s]
    return rows


def held_out_shocks(fold, variant=VARIANT, base=None, fold_list=None):
    """The simulator's shock sizes from the held-out innings of every fold but this one ({L_match, L_side, L_inn}), and
    what they rest on. A side bats once, so the batting-side part is zero and the innings part holds it."""
    from models.intl.uncertainty import sizing
    fl = list(fold_list or folds.STANDARD)
    for f in fl:
        if not (folds.fold_dir(variant, f, base) / "resid.parquet").exists():
            from models.intl.backtest import resid
            resid.resid_fold(variant, f, base, key="odi")
    s = sizing.fold_sizes(variant, fold, "lofo", base, fl)
    if fold in s["folds"]:
        raise RuntimeError(f"{fold} would size its own shocks")
    return {sizing.KEYS[a]: sizing.chol(s["S"][a]) for a in sizing.AXES}, s


def simulate_fold(fold, variant=VARIANT, name="base", n=N_SIMS, base=None, procs=3, force=False, cli=simulate.CLI, plans="real",
                  shocks="insample"):
    """Simulate a fold's held-out ODIs with ratings frozen at the cut-off. Writes <variant>/<fold>/sim_<name>.parquet.
    plans: the match's "real" overs and batting orders, or "projected": overs from before the cut-off, orders from earlier
    matches. shocks: the fold's own "insample" sizes, or "heldout" from the other folds' held-out innings."""
    d = folds.fold_dir(variant, fold, base)
    out = d / f"sim_{name}.parquet"
    if out.exists() and not force:
        return pd.read_parquet(out)
    sp_path = d / "sim_params.json"
    sp = json.loads(sp_path.read_text())
    if shocks == "heldout":
        L, s = held_out_shocks(fold, variant, base)
        sp["shock"].update(L)
        sp_path = d / f"sim_params_{name}.json"
        sp_path.write_text(json.dumps(sp, separators=(",", ":")))
        print(f"[{variant}/{fold}] shocks from {s['matches']} held-out ODIs of {len(s['folds'])} folds: "
              + ", ".join(f"{a} {np.sqrt(np.diag(s['S'][a])).round(3).tolist()}" for a in ("match", "inn")), flush=True)
    lo, hi = folds.window(fold)
    m, f, styles = held_out(lo, hi)
    before = pd.read_parquet(folds.data_dir(fold, "odi", base) / "frame.parquet", columns=["match_id", "date", "bowler", "phase", "legal"])
    assert before["date"].max() < lo
    usage = fold_usage(fold, variant, base) if plans == "projected" else None
    jobs, rows = build_jobs(sp, m, f, styles, fold, n, usual_overs(before), usage, simulate.newcomers(d), simulate.slots("odi") if usage is not None else None)
    rows = collect(rows, simulate.run_jobs(sp_path, jobs, Path(cli), procs))
    rows["variant"], rows["sim"] = variant, name
    rows.to_parquet(out, index=False)
    print(f"[{variant}/{fold}] {len(rows)} of {len(m)} ODIs simulated ({name}); unrated player slots {int(rows['unrated'].sum())}"
          + (f"; projected plans {int(rows['projected'].sum())} of {2 * len(rows)}" if usage is not None else ""), flush=True)
    return rows


def load_sims(fold_list, variant=VARIANT, name="base", base=None):
    out = [pd.read_parquet(folds.fold_dir(variant, f, base) / f"sim_{name}.parquet") for f in fold_list]
    return pd.concat(out, ignore_index=True).drop_duplicates("match_id").sort_values(["date", "match_id"]).reset_index(drop=True)


# %% Elo
def first_ratings(m, assoc=1500.0):
    """Every side's first rating: the Test benchmark's for full members, `assoc` for the rest."""
    return {**{t: assoc for t in set(m["A"]) | set(m["B"]) if t not in config.FULL_MEMBERS}, **elo_mod.START}


def tune_elo(m, end, start=ELO_START, grid=ELO_GRID):
    """The grid point with the lowest log loss on decided ODIs in [start, end). Reads no match from `end` on."""
    import itertools
    m = m[m["date"] < end].reset_index(drop=True)
    best = None
    for K, H, dec, assoc in itertools.product(grid["K"], grid["H"], grid["decay"], grid.get("assoc", (1500.0,))):
        ll, n = elo_mod.twoway_ll(m, elo_mod.run(m, K, H, dec, start=first_ratings(m, assoc))[0], start, end)
        if best is None or ll < best["ll"]:
            best = dict(ll=ll, n=n, K=K, H=H, decay=dec, assoc=assoc)
    return best


def build_elo(fold_list, path=None, out=None, params=None):
    """Elo's expected score of side A for every ODI with a result: live (elo_A) and frozen at the cut-off of the
    fold whose window holds the match (elo_cut_A). Tuned on decided ODIs before the first fold's cut-off. elo0_A is the
    benchmark as first declared, where every associate starts at 1500, tuned on its own grid."""
    m = elo_mod.matches(path or MATCHES)
    first = min(folds.cut_of(f) for f in fold_list)
    t = params or tune_elo(m, str(first.date()))
    t0 = params or tune_elo(m, str(first.date()), grid=ELO_GRID0)
    R0 = first_ratings(m, t.get("assoc", 1500.0))
    m["elo_A"] = elo_mod.run(m, t["K"], t["H"], t["decay"], start=R0)[0]
    m["elo0_A"] = elo_mod.run(m, t0["K"], t0["H"], t0["decay"])[0]
    m["elo_cut_A"] = np.nan
    for f in fold_list:
        lo, hi = folds.window(f)
        k = ((m["date"] >= lo) & (m["date"] < hi)).to_numpy()
        m.loc[k, "elo_cut_A"] = elo_mod.run(m, t["K"], t["H"], t["decay"], freeze=lo, start=R0)[0][k]
    m = m[["match_id", "date", "A", "B", "home", "sA", "result", "elo_A", "elo_cut_A", "elo0_A"]].assign(
        K=t["K"], H=t["H"], decay=t["decay"], assoc=t.get("assoc", 1500.0), tuned_to=str(first.date()), tune_ll=t.get("ll", np.nan),
        tune_n=t.get("n", 0), K0=t0["K"], H0=t0["H"], decay0=t0["decay"], tune_ll0=t0.get("ll", np.nan))
    if out is not False:
        p = Path(out or folds.BASE / "elo_odi.parquet")
        p.parent.mkdir(parents=True, exist_ok=True)
        m.to_parquet(p, index=False)
    return m


def load_elo():
    """The Elo of both halves of the walk-forward: each file froze its ratings at the cut-offs of its own folds (2019-22, 2023-26)."""
    e = pd.read_parquet(folds.BASE / "elo_odi.parquet")
    p = folds.BASE / "elo_odi_2019_2022.parquet"
    if p.exists():
        a = pd.read_parquet(p)
        if list(a["match_id"]) != list(e["match_id"]) or not np.allclose(a["elo_A"], e["elo_A"], equal_nan=True):
            raise RuntimeError("the two halves of the ODI walk-forward rest on different Elo ratings: build both again")
        e["elo_cut_A"] = e["elo_cut_A"].fillna(a["elo_cut_A"])
    return e


# %% scoring
def outcome(res):
    """1 if side A won, 0 if side B won, 0.5 for a tie."""
    return {"A": 1.0, "B": 0.0}.get(res, 0.5)


def half_tie(pa, ptie):
    """The forecast that is scored: P(A wins) plus half P(tie)."""
    return np.asarray(pa, float) + 0.5 * np.asarray(ptie, float)


def ll_each(p, y):
    """Log loss per match against an outcome of 1, 0 or 0.5 (probabilities clipped as in scoring.ll2)."""
    return scoring.ll2_each(p, y)


def blend(p, q, w=0.5):
    """A fixed mix of two probabilities in log-odds: weight w on p."""
    z = w * scoring.logit(p) + (1 - w) * scoring.logit(q)
    return 1 / (1 + np.exp(-z))


def consensus(prices, fresh=TOSS_FRESH):
    """One row per match: m_<state> the median over sources of the first side's price, n_<state> how many sources.
    post_toss holds only quotes made after the toss (under `fresh` minutes old); post_toss_any holds them all."""
    toss = prices["state"] == "post_toss"
    prices = pd.concat([prices[~toss | (prices["age_min"] < fresh)], prices[toss].assign(state="post_toss_any")])
    g = prices.groupby(["match_id", "state"])["p_team1_half"]
    out = g.median().unstack("state").add_prefix("m_").join(g.size().unstack("state").add_prefix("n_"))
    return out.reset_index()


def to_side_a(p_team1, a, team1):
    """A price of Cricsheet's first side turned to side A's."""
    p = np.asarray(p_team1, float)
    return np.where(np.asarray(a) == np.asarray(team1), p, 1 - p)


LEVELS = {"": 95.0, "_975": 97.5, "_983": 100 - 5 / 3}     # one test, two rules, three rules


def diff_row(name, la, lb, groups=None, n_boot=10000):
    """Mean of loss a minus loss b with a paired bootstrap interval at each of LEVELS, over matches and, if groups are
    given, over whole series (lo_series, ...)."""
    r = dict(comparison=name, n=int(len(la)))
    series = groups is not None and len(pd.unique(groups)) >= 5
    for tag, level in LEVELS.items():
        b = scoring.paired_bootstrap(la, lb, n=n_boot, level=level)
        r.update({"diff": b["diff"], f"lo{tag}": b["lo"], f"hi{tag}": b["hi"]})
        if series:
            b = scoring.paired_bootstrap(la, lb, n=n_boot, groups=groups, level=level)
            r.update({f"lo{tag}_series": b["lo"], f"hi{tag}_series": b["hi"]})
    return r


def verdict(lo, hi):
    """The wording rule: better or worse only if the interval excludes zero."""
    if np.isnan(lo) or np.isnan(hi):
        return "too few matches for an interval"
    return "better" if hi < 0 else ("worse" if lo > 0 else "interval includes zero")


def series_key(d):
    """The unit resampled by series: an event's season between the same two sides."""
    return d["event"].astype(str) + "|" + d["season"].astype(str) + "|" + d["A"] + "|" + d["B"]


def frame(fold_list, variant=VARIANT, name="base", base=None, elo=None, prices=None, also=()):
    """One row per held-out ODI: facts, the model's forecasts (f_pre, f_toss), Elo, the market consensus for side A.
    also: other (label, variant, name) entries; their forecasts come as f_pre_<label>, f_toss_<label>."""
    d = load_sims(fold_list, variant, name, base)
    d["f_pre"], d["f_toss"] = half_tie(d["p_A"], d["p_tie"]), half_tie(d["q_A"], d["q_tie"])
    for label, v, nm in also:
        x = load_sims(fold_list, v, nm, base)
        x[f"f_pre_{label}"], x[f"f_toss_{label}"] = half_tie(x["p_A"], x["p_tie"]), half_tie(x["q_A"], x["q_tie"])
        d = d.merge(x[["match_id", f"f_pre_{label}", f"f_toss_{label}"]], on="match_id", how="left")
    e = elo if elo is not None else load_elo()
    e = e.assign(match_id=e["match_id"].astype(str)).rename(columns={"A": "elo_side_A"})
    d = d.merge(e[["match_id", "elo_side_A", "elo_A", "elo_cut_A"] + [c for c in ("elo0_A",) if c in e]], on="match_id", how="left")
    if d["elo_A"].isna().any() or d["elo_cut_A"].isna().any() or (d["elo_side_A"] != d["A"]).any():
        raise RuntimeError("a held-out ODI has no Elo forecast, live or frozen, or its sides are the other way round")
    d = d.drop(columns="elo_side_A")
    if prices is not None:
        c = consensus(prices.assign(match_id=prices["match_id"].astype(str)))
        d = d.merge(c, on="match_id", how="left")
        for st in STATES:
            if f"m_{st}" in d:
                d[f"mkt_{st}"] = to_side_a(d[f"m_{st}"], d["A"], d["team1"])
    d["series"] = series_key(d)
    return d


def loss_table(d, cols):
    """Log loss, favourite quoted and won, and the best log-odds scale for each forecaster column."""
    y = d["y"].to_numpy()
    dec = y != 0.5
    rows = []
    for label, p in cols.items():
        p = np.asarray(p, float)
        r = dict(forecaster=label, n=int(len(y)), log_loss=float(ll_each(p, y).mean()), brier=float(np.mean((p - y) ** 2)))
        if label != "coin" and dec.sum() >= 5:
            r["fav_said"], r["fav_won"] = scoring.favourite(p[dec], y[dec])
            r["scale"] = scoring.temper(p[dec], y[dec])[0]
        rows.append(r)
    return pd.DataFrame(rows)


def outcome_tables(d, n_boot=10000, suffix=""):
    """Model, Elo and coin on a set of matches: the loss table and the paired differences."""
    y, g = d["y"].to_numpy(), d["series"].to_numpy()
    f = d[f"f_pre{suffix}"].to_numpy()
    cols = {"model, pre-toss": f, "model, toss known": d[f"f_toss{suffix}"].to_numpy(), "Elo": d["elo_A"].to_numpy(),
            "Elo frozen at cut-off": d["elo_cut_A"].to_numpy(), "blend: half model, half Elo": blend(f, d["elo_A"].to_numpy()),
            "coin": np.full(len(d), 0.5)}
    if "elo0_A" in d:
        cols["Elo as first declared"] = d["elo0_A"].to_numpy()
    L = {k: ll_each(v, y) for k, v in cols.items()}
    diffs = [diff_row("model minus Elo", L["model, pre-toss"], L["Elo"], g, n_boot),
             diff_row("model minus coin", L["model, pre-toss"], L["coin"], g, n_boot),
             diff_row("Elo minus coin", L["Elo"], L["coin"], g, n_boot),
             diff_row("model minus Elo frozen at cut-off", L["model, pre-toss"], L["Elo frozen at cut-off"], g, n_boot),
             diff_row("blend minus Elo", L["blend: half model, half Elo"], L["Elo"], g, n_boot),
             diff_row("blend minus model", L["blend: half model, half Elo"], L["model, pre-toss"], g, n_boot),
             diff_row("model toss known minus model pre-toss", L["model, toss known"], L["model, pre-toss"], g, n_boot)]
    if "elo0_A" in d:
        diffs.append(diff_row("model minus Elo as first declared", L["model, pre-toss"], L["Elo as first declared"], g, n_boot))
    return loss_table(d, cols), pd.DataFrame(diffs)


def market_tables(d, n_boot=10000, suffix=""):
    """On the priced ODIs, per state: losses of model, Elo, blend, market and coin, and each minus the market."""
    losses, diffs = [], []
    for st in STATES:
        if f"mkt_{st}" not in d:
            continue
        j = d[d[f"mkt_{st}"].notna()]
        if not len(j):
            continue
        y, g, mk = j["y"].to_numpy(), j["series"].to_numpy(), j[f"mkt_{st}"].to_numpy()
        pre, toss, e = j[f"f_pre{suffix}"].to_numpy(), j[f"f_toss{suffix}"].to_numpy(), j["elo_A"].to_numpy()
        cols = {"market": mk, "model, pre-toss": pre, "model, toss known": toss, "Elo": e,
                "blend: half model, half Elo": blend(pre, e), "coin": np.full(len(j), 0.5)}
        t = loss_table(j, cols)
        t.insert(0, "state", st)
        losses.append(t)
        L = {k: ll_each(v, y) for k, v in cols.items()}
        known = st.startswith("post_toss")
        head = "model, toss known" if known else "model, pre-toss"
        for nm, key in ((f"model minus market ({'toss known' if known else 'pre-toss'})", head),
                        ("model pre-toss minus market", "model, pre-toss") if known else (None, None),
                        ("Elo minus market", "Elo"), ("blend minus market", "blend: half model, half Elo"),
                        ("coin minus market", "coin")):
            if nm:
                diffs.append(dict(state=st, **diff_row(nm, L[key], L["market"], g, n_boot)))
    if not losses:
        return pd.DataFrame(), pd.DataFrame()
    return pd.concat(losses, ignore_index=True), pd.DataFrame(diffs)


T1_QUANTILES = {"q05_t1": 0.05, "q25_t1": 0.25, "q50_t1": 0.5, "q75_t1": 0.75, "q95_t1": 0.95}


def totals(d, n_boot=10000):
    """First-innings totals of full-length first innings: forecast minus actual, how often the 90% and 50% ranges held the
    total (95% intervals from resampling whole series), and the mean quantile loss in runs."""
    j = d[d["t1_full"].astype(bool)]
    if not len(j):
        return {}
    y, mu = j["t1"].to_numpy(), j["x_t1"].to_numpy()
    out = dict(n=int(len(j)), bias=float((mu - y).mean()), mae=float(np.abs(mu - y).mean()),
               sd_ratio=float(np.sqrt(((y - mu) ** 2).mean()) / j["sd_t1"].mean()),
               quantile_loss=float(np.mean(scoring.pinball(j[list(T1_QUANTILES)], list(T1_QUANTILES.values()), y))))
    for k, a, b in (("in_90", "q05_t1", "q95_t1"), ("in_50", "q25_t1", "q75_t1")):
        hit = ((y >= j[a]) & (y <= j[b])).to_numpy(float)
        r = scoring.paired_bootstrap(hit, np.zeros(len(j)), n=n_boot, groups=series_key(j).to_numpy())
        out[k], out[k + "_lo"], out[k + "_hi"] = r["diff"], r["lo"], r["hi"]
    return out


# %% report
def report(fold_list, variant=VARIANT, name="base", also=(), out=OUT, n_boot=10000, base=None, extra_prices=()):
    """Print every declared table and write them with the per-match forecasts under `out`. extra_prices: price tables
    added to the tracked one, such as data/processed/intl/betfair_archive/odi.csv.gz."""
    prices = pd.concat([pd.read_csv(p, dtype={"match_id": str}) for p in (PRICES, *extra_prices)], ignore_index=True)
    also = [(x.split(":")[1] if ":" in x else x, x.split(":")[0], x.split(":")[1] if ":" in x else name) for x in also]
    d = frame(fold_list, variant, name, base, prices=prices, also=also)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    res = {"folds": list(fold_list), "variant": variant, "matches": int(len(d)), "ties": int((d["y"] == 0.5).sum()),
           "first": str(d["date"].min().date()), "last": str(d["date"].max().date()), "reduced": int(d["reduced"].sum()),
           "unrated_slots": int(d["unrated"].sum()), "n_boot": n_boot}
    e = pd.read_parquet(folds.BASE / "elo_odi.parquet").iloc[0]
    res["elo"] = {k: (float(e[k]) if k != "tuned_to" else str(e[k])) for k in e.index
                  if k in ("K", "H", "decay", "assoc", "tuned_to", "tune_ll", "tune_n", "K0", "H0", "decay0", "tune_ll0")}
    fm = d["A"].isin(config.FULL_MEMBERS) & d["B"].isin(config.FULL_MEMBERS)
    priced = d[[c for c in d.columns if c.startswith("mkt_")]].notna().any(axis=1)
    sets = {"all": d, "full_members": d[fm], "other": d[~fm], "priced": d[priced]}
    sets.update({f"fold_{f}": d[d["fold"] == f] for f in fold_list})
    tabs = {}
    for k, s in sets.items():
        if len(s) < 5:
            continue
        lt, df = outcome_tables(s.reset_index(drop=True), n_boot)
        tabs[k] = (lt, df)
        lt.assign(set=k).to_csv(out / f"loss_{k}.csv", index=False)
        df.assign(set=k).to_csv(out / f"diff_{k}.csv", index=False)
        res[k] = {"n": int(len(s)), "loss": lt.to_dict(orient="records"), "diff": df.to_dict(orient="records")}
    for k in ("all", "full_members", "priced"):
        if k in tabs:
            print(f"\n== {k}: {len(sets[k])} held-out ODIs")
            print(tabs[k][0].round(4).to_string(index=False))
            print(tabs[k][1].round(4).to_string(index=False))
    print("\n== model minus Elo by fold")
    print(pd.DataFrame([dict(fold=f, **tabs[f"fold_{f}"][1].iloc[0]) for f in fold_list if f"fold_{f}" in tabs]).round(4).to_string(index=False))
    ml, md = market_tables(d, n_boot)
    if len(ml):
        ml.to_csv(out / "market_loss.csv", index=False)
        md.to_csv(out / "market_diff.csv", index=False)
        res["market"] = {"loss": ml.to_dict(orient="records"), "diff": md.to_dict(orient="records")}
        print("\n== priced ODIs, by state")
        print(ml.round(4).to_string(index=False))
        print(md.round(4).to_string(index=False))
    y = d["y"].to_numpy()
    dec = y != 0.5
    cal = scoring.calibration_table(d["f_pre"].to_numpy()[dec], y[dec]).merge(
        scoring.calibration_table(d["elo_A"].to_numpy()[dec], y[dec]), on="bin", suffixes=("", "_elo"))
    cal.to_csv(out / "calibration.csv", index=False)
    res["calibration"] = cal.to_dict(orient="records")
    h = d["home"].eq("A").to_numpy()
    res["home"] = {"n": int(h.sum()), "said": float(d["f_pre"][h].mean()), "won": float(y[h].mean()), "elo_said": float(d["elo_A"][h].mean())}
    res["bat_first"] = {"n": int(len(d)), "won": float(np.mean(np.where(d["first"] == "A", y, 1 - y))),
                        "said": float(np.mean(np.where(d["first"] == "A", d["f_toss"], 1 - d["f_toss"])))}
    res["totals"] = totals(d, n_boot)
    print("\n== favourites by quoted chance, decided ODIs (model | Elo)")
    print(cal.round(3).to_string(index=False))
    print("home", res["home"], "\nbat first", res["bat_first"], "\nfirst-innings totals", res["totals"])
    for v, v_from, v_name in also:
        s = d[d[f"f_pre_{v}"].notna()].reset_index(drop=True)
        lt, df = outcome_tables(s, n_boot, suffix=f"_{v}")
        g = s["series"].to_numpy()
        extra = diff_row(f"{v} minus {variant}", ll_each(s[f"f_pre_{v}"], s["y"]), ll_each(s["f_pre"], s["y"]), g, n_boot)
        vl, vd = market_tables(s, n_boot, suffix=f"_{v}")
        res[f"also_{v}"] = {"n": int(len(s)), "loss": lt.to_dict(orient="records"), "diff": df.to_dict(orient="records"),
                            "vs_base": extra, "market_diff": vd.to_dict(orient="records"),
                            "totals": totals(load_sims(fold_list, v_from, v_name, base), n_boot)}
        print(f"\n== variant {v}: {len(s)} ODIs")
        print(lt.round(4).to_string(index=False))
        print(df.round(4).to_string(index=False))
        print(pd.DataFrame([extra]).round(4).to_string(index=False))
        print("first-innings totals", res[f"also_{v}"]["totals"])
        if len(vd):
            print(vd.round(4).to_string(index=False))
    keep = ["match_id", "date", "fold", "A", "B", "team1", "team2", "country", "venue", "home", "first", "res", "y", "reduced",
            "unrated", "p_A", "p_B", "p_tie", "q_A", "q_B", "q_tie", "f_pre", "f_toss", "elo_A", "elo_cut_A", "elo0_A", "x_t1", "t1", "t1_full"]
    keep += [c for c in d.columns if c.startswith(("mkt_", "n_", "f_pre_", "f_toss_"))]
    d[keep].round(5).to_csv(out / "forecasts.csv", index=False)
    (out / "results.json").write_text(json.dumps(res, indent=1, default=float) + "\n")
    print(f"\nwrote {out}/forecasts.csv ({len(d)} ODIs) and results.json")
    return d, res


# %% command line
def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m models.intl.backtest.odi")
    ap.add_argument("cmd", choices=["fit", "rate", "sim", "elo", "report"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--variant", default=VARIANT)
    ap.add_argument("--warm", default="prev")
    ap.add_argument("--maxiter", type=int, default=600)
    ap.add_argument("--from", dest="fit_from", default=VARIANT)
    ap.add_argument("--fmt")
    ap.add_argument("--name", default="base")
    ap.add_argument("--n", type=int, default=N_SIMS)
    ap.add_argument("--also", default="")
    ap.add_argument("--prices", default="", help="more price tables, separated by commas")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--plans", choices=["real", "projected"], default="real")
    ap.add_argument("--shocks", choices=["insample", "heldout"], default="insample")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    args = list(a.args)
    variant = args.pop(0) if a.cmd == "rate" else a.variant
    fl = args or folds.STANDARD
    if a.cmd == "elo":
        e = build_elo(fl)
        r = e.iloc[0]
        print(f"ODI Elo tuned on {int(r.tune_n)} decided ODIs, {ELO_START} to {r.tuned_to}: K={r.K} H={r.H} decay={r.decay} "
              f"associates start at {r.assoc:.0f}, log loss {r.tune_ll:.4f} (as first declared: K={r.K0} H={r.H0} decay={r.decay0}, {r.tune_ll0:.4f})")
        return
    if a.cmd == "report":
        report(fl, variant, a.name, [v for v in a.also.split(",") if v], a.out, extra_prices=[p for p in a.prices.split(",") if p])
        return
    for f in fl:
        if a.cmd == "fit":
            fit_fold(f, variant, None if a.warm == "none" else a.warm, a.maxiter, force=a.force)
        elif a.cmd == "rate":
            rate_fold(variant, f, a.fit_from, json.loads(a.fmt) if a.fmt else None, force=a.force)
        else:
            simulate_fold(f, variant, a.name, a.n, force=a.force, plans=a.plans, shocks=a.shocks)


if __name__ == "__main__":
    main(sys.argv[1:])
