"""Diagnostics: walk-forward per-ball calibration, a replay of real matches through the simulator (in sample), and for
Tests the walk-forward match backtest and the market comparison, read from a small tracked snapshot
(models/intl/static/walkforward_test.json, written by python -m models.intl.backtest.snapshot) so the build does
not need the backtest cache.

Usage: python -m models.intl.diagnostics odi|test
"""
# %% imports
import json
import pickle
import sys

import numpy as np
import pandas as pd

from models.intl.backtest.scoring import calibration
from models.intl.config import FORMATS, ROOT, STATIC
from models.intl.final_fit import hyper
from models.intl.fit import load, probs_from_eta
from models.intl.ratings import total_row
from models.intl.simrun import run_jobs
from models.intl.team import odi_plan, share_plan
from models.intl.terms import swing_rows

BACKTEST = ROOT / "data" / "backtest"
REPLAY_SINCE = {"test": "2022-01-01", "odi": "2023-07-01"}
REPLAY_SIMS = 300


# %% holdout calibration


def holdout(fmt, f, exs):
    """How the chances of held-out deliveries hold up: on the sixteen folds of the confirmation (models/intl/backtest/confirm.py) for a model with
    sized priors, which writes them down; otherwise on the two folds of models/intl/holdout.py."""
    done = BACKTEST / fmt.key / "sized_calibration.json"
    if "priors" in hyper(fmt)[1] and done.exists():
        return json.loads(done.read_text())
    p = fmt.proc / "holdout_eta.npz"
    if not p.exists():
        return None
    z = np.load(p, allow_pickle=True)
    r = f.iloc[z["row"]].reset_index(drop=True)
    P = probs_from_eta(z["eta"].astype(float))
    folds = []
    for k, (lo, hi) in enumerate(fmt.cutoffs):
        rk = r[z["fold"] == k]
        folds.append({"from": lo, "to": str(rk["date"].max().date()) if len(rk) else hi, "balls": int(len(rk)),
                      "matches": int(rk["match_id"].nunique())})
    return calibration(P, r, total_row(P, exs), folds)


def tuning(fmt):
    """Rows of the per-ball tuning search. The search files are not tracked: without them the rows of the previous
    build's diagnostics are kept (the search itself has not been re-run)."""
    H, lam = hyper(fmt)
    rows = []
    for k in (1, 2, 3):
        p = fmt.proc / f"tuning_r{k}.json"
        if p.exists():
            for r in json.loads(p.read_text()):
                rows.append({"name": r["name"] if k == 1 else f"round {k}: {r['name']}", "half_life": r["half_life"], "ll": r["ll"],
                             "d_vs_base": r.get("d_vs_base"), "d_se": r.get("d_se"), "ll_folds": r["ll_folds"],
                             "adopted": bool(r["half_life"] == H and r["lam"] == lam)})
    prev = fmt.export / "diagnostics.json"
    if not rows and prev.exists():
        rows = json.loads(prev.read_text()).get("tuning") or []
    return rows


def walkforward(fmt):
    """The walk-forward match backtest and market comparison from the tracked snapshot (Tests), or None."""
    p = STATIC / f"walkforward_{fmt.key}.json"
    return json.loads(p.read_text()) if p.exists() else None


def confirmed(key):
    """The one run of a model with sized priors on the matches of 2019 to 2026 (data/backtest/<format>/sized.json), as the page shows it."""
    S = json.loads((BACKTEST / key / "sized.json").read_text())
    M, C = S["matches"], S["context"]
    rows = [{"name": "Winner of decided matches", "n": M["two_way"]["matches"], **{k: M["two_way"][k] for k in ("new", "old")}, "elo": M["elo"], **M["two_way"]["new_minus_old"]}]
    if "published" in M:
        rows.append({"name": "The same, with Elo mixed in as in the fixtures", "n": M["published"]["matches"], **{k: M["published"][k] for k in ("new", "old")}, **M["published"]["new_minus_old"]})
    if "three_way" in M:
        rows.append({"name": "Win, draw or loss", "n": M["three_way"]["matches"], **{k: M["three_way"][k] for k in ("new", "old")}, **M["three_way"]["new_minus_old"]})
    rows.append({"name": "Winner, toss known", "n": C["after_the_toss"]["matches"], **{k: C["after_the_toss"][k] for k in ("new", "old")}, **C["after_the_toss"]["new_minus_old"]})
    N = C["new"]
    return {"matches": C["matches"], "decided": M["two_way"]["matches"], "rows": rows, "favourites": [r for r in N["favourites"] if r["n"]], "slope": N["slope"],
            "home": N["home"], **({"draws": N["draws"]} if "draws" in N else {}), "first_innings": {k: N["first_innings"][k] for k in ("n", "bias", "in_90", "in_50")}}


# %% replay of real matches


def replay(fmt, f):
    """Each real match re-simulated with the real XIs, batting order of appearance, each bowler's real workload
    by phase, ground and side batting first."""
    key = fmt.key
    m = pd.read_parquet(fmt.proc / "matches.parquet")
    m = m[(m["date"] >= REPLAY_SINCE[key]) & (~m["reduced"])].sort_values("date")
    sp = json.loads((fmt.export / "sim_params.json").read_text())
    fr = f[f["date"] >= REPLAY_SINCE[key]]
    pos = fr.drop_duplicates(["match_id", "bat_team", "batter"]).groupby(["match_id", "bat_team"], observed=True)
    order_of = {k: g.sort_values(["inn", "bat_pos"])["batter"].tolist() for k, g in pos}
    lg = fr[fr["legal"]]
    use = lg.groupby(["match_id", "bowl_team", "bowler", "phase"], observed=True).size().rename("b").reset_index()
    tot = lg.groupby(["match_id", "bowl_team", "phase"], observed=True).size().rename("tb").reset_index()
    use = use.merge(tot, on=["match_id", "bowl_team", "phase"])
    jobs, act = [], {}
    for r in m.itertuples():
        inns = json.loads(r.innings)
        players = json.loads(r.players)
        if len(inns) < 2 or any(len(players.get(t, [])) < 11 for t in (r.team1, r.team2)):
            continue
        first = inns[0]["team"]
        second = r.team2 if first == r.team1 else r.team1
        spec = {}
        for t in (first, second):
            seen = order_of.get((r.match_id, t), [])
            order = seen + [p for p in players[t] if p not in seen]
            u = use[(use["match_id"] == r.match_id) & (use["bowl_team"].astype(str) == t)]
            q = {}
            for b, g in u.groupby("bowler"):
                v = [0.0, 0.0, 0.0]
                for ph, bb, tb in zip(g["phase"], g["b"], g["tb"]):
                    v[int(ph)] = bb / 6.0 if key == "odi" else bb / tb
                if b in order:
                    q[b] = v
            if len(q) < (5 if key == "odi" else 2):
                spec = None
                break
            plan = odi_plan(fmt, q) if key == "odi" else share_plan(q)
            spec[t] = {"name": t, "order": order[:11], "plan": plan, "kept": True}
        if not spec:
            continue
        venue = r.venue if r.venue in sp["venues"] else None
        country = r.country if r.country in sp["env"] else "_default"
        home = "A" if first == r.country else ("B" if second == r.country else None)
        jobs.append({"id": r.match_id, "A": spec[first], "B": spec[second], "n": REPLAY_SIMS, "seed": 17 + len(jobs),
                     "opts": {"venue": venue, "country": country, "home": home, "batFirst": "A"},
                     "hists": ["A.t1", "B.t1", "match.total"]})
        a = {"t1A": inns[0]["runs"], "t1B": inns[1]["runs"], "wA": inns[0]["wkts"], "wB": inns[1]["wkts"],
             "decA": inns[0]["declared"], "aoA": inns[0]["wkts"] >= 10 - inns[0].get("absent", 0),
             "result": "draw" if r.result == "draw" else ("tie" if r.result == "tie" else ("A" if r.winner == first else "B")),
             "overs": r.m_legal / 6.0, "fo": any(x.get("follow_on") for x in inns),
             "fo_ok": len(inns) >= 2 and inns[0]["runs"] - inns[1]["runs"] >= 200, "ov1": inns[0]["legal"] / 6.0,
             "runs": sum(x["runs"] for x in inns)}
        if key == "test":
            a["t2"] = [x["runs"] for x in inns[2:]]
        act[r.match_id] = a
    res = run_jobs(fmt.export / "sim_params.json", jobs)
    A = pd.DataFrame.from_dict(act, orient="index")
    S = {i: res[i]["summary"] for i in A.index}
    g = lambda fn: np.array([fn(S[i]) for i in A.index], float)
    # where each real first-innings total fell in its simulated distribution (randomised within ties)
    rng = np.random.default_rng(0)
    pit, sd_sim = [], []
    for i in A.index:
        h = np.asarray(res[i]["hists"]["A.t1"], float)
        x = int(A.loc[i, "t1A"])
        below = h[:x].sum() if x < len(h) else h.sum()
        at = h[x] if x < len(h) else 0.0
        pit.append((below + rng.random() * at) / h.sum())
        v = np.arange(len(h))
        mu = (v * h).sum() / h.sum()
        sd_sim.append(np.sqrt(((v - mu) ** 2 * h).sum() / h.sum()))
    pit = np.array(pit)

    def total_sd(path, means):
        """SD of a simulated quantity over the whole replay: spread within each match plus spread of the match means."""
        within = []
        for i in A.index:
            h = np.asarray(res[i]["hists"][path], float)
            v = np.arange(len(h))
            mu = (v * h).sum() / h.sum()
            within.append(((v - mu) ** 2 * h).sum() / h.sum())
        return float(np.sqrt(np.mean(within) + np.var(means)))

    # do the two sides' first innings move together as much as in real matches? (the shared pitch)
    corr_real = float(np.corrcoef(A["t1A"], A["t1B"])[0, 1])
    pA = g(lambda s: s["p_A"])
    won = (A["result"] == "A").to_numpy().astype(float)
    rows = [
        {"metric": "First innings of the match: mean total", "actual": A["t1A"].mean(), "sim": g(lambda s: s["A"]["t1_mean"]).mean()},
        {"metric": "First innings of the match: SD of totals", "actual": A["t1A"].std(),
         "sim": float(np.sqrt(np.mean(np.square(sd_sim)) + np.var(g(lambda s: s["A"]["t1_mean"]))))},
        {"metric": "First innings: wickets lost", "actual": A["wA"].mean(), "sim": g(lambda s: s["A"]["w1_mean"]).mean()},
        {"metric": "First innings: all out (%)", "actual": 100 * A["aoA"].mean(), "sim": 100 * g(lambda s: s["A"]["p_allout1"]).mean()},
        {"metric": "First innings: overs", "actual": A["ov1"].mean(), "sim": g(lambda s: s["A"]["overs1_mean"]).mean()},
        {"metric": "Side batting first wins (%)", "actual": 100 * won.mean(), "sim": 100 * pA.mean()},
        {"metric": "Match runs", "actual": A["runs"].mean(), "sim": g(lambda s: s["match_runs"]).mean()},
        {"metric": "Match runs: SD", "actual": A["runs"].std(), "sim": total_sd("match.total", g(lambda s: s["match_runs"]))},
    ]
    if key == "test":
        rows += [
            {"metric": "Second side's first innings: mean total", "actual": A["t1B"].mean(), "sim": g(lambda s: s["B"]["t1_mean"]).mean()},
            {"metric": "First innings: declared (%)", "actual": 100 * A["decA"].mean(), "sim": 100 * g(lambda s: s["A"]["p_decl1"]).mean()},
            {"metric": "Draw (%)", "actual": 100 * (A["result"] == "draw").mean(), "sim": 100 * g(lambda s: s["p_draw"]).mean()},
            {"metric": "Overs bowled in the match", "actual": A["overs"].mean(), "sim": g(lambda s: s["overs_mean"]).mean()},
            {"metric": "Follow-on enforced (%)", "actual": 100 * A["fo"].mean(), "sim": 100 * g(lambda s: s["p_follow_on"]).mean()},
            {"metric": "Second-innings totals (third and fourth innings of the match)",
             "actual": float(np.mean([x for v in A["t2"] for x in v])),
             "sim": float(np.mean([np.mean([t for t in (S[i]["A"]["t2_mean"], S[i]["B"]["t2_mean"]) if t is not None]) for i in A.index]))},
        ]
    else:
        rows += [
            {"metric": "Tie (%)", "actual": 100 * (A["result"] == "tie").mean(), "sim": 100 * g(lambda s: s["p_tie"]).mean()},
            {"metric": "First innings: runs in overs 1-10", "actual": float(first10(fr, A.index)), "sim": g(lambda s: s["A"]["pp_mean"]).mean()},
        ]
    # pre-match win probability of the side batting first, in fifths (draws and ties count as not won)
    q = np.quantile(pA, [0.2, 0.4, 0.6, 0.8])
    b = np.searchsorted(q, pA)
    cal = [{"bin": f"{100 * pA[b == k].min():.0f}-{100 * pA[b == k].max():.0f}%", "n": int((b == k).sum()),
            "pred": float(pA[b == k].mean()), "obs": float(won[b == k].mean())} for k in range(5) if (b == k).any()]
    brier = float(np.mean((pA - won) ** 2))
    base = float(np.mean((won.mean() - won) ** 2))
    return {"matches": int(len(A)), "since": REPLAY_SINCE[key], "sims": REPLAY_SIMS, "rows": rows,
            "pit": (np.bincount(np.minimum((pit * 10).astype(int), 9), minlength=10) / len(pit)).tolist(),
            "result_calibration": cal, "brier": brier, "brier_base_rate": base,
            "note": ("Each match is re-simulated with the real XIs, batting order of appearance, each bowler's real share of the "
                     "bowling by phase, the ground and the side that batted first. The ratings were fitted on these same "
                     "matches, so this checks that the simulator turns per-ball probabilities into realistic matches. It is "
                     "not evidence of predictive skill, and the win-probability table flatters the model for the same reason.")}


def first10(fr, ids):
    d = fr[(fr["inn"] == 1) & (fr["over"] < 10) & fr["match_id"].isin(ids)]
    return d.groupby("match_id")["runs_total"].sum().mean()


# %% home advantage as the simulator plays it


def home_edge(fmt):
    """The top four sides against each other in average conditions, each pairing played with one side at home,
    on neutral ground and with the other at home. A neutral ground should sit between the two."""
    teams = json.loads((fmt.export / "teams.json").read_text())["teams"][:4]
    spec = lambda t: {"name": t["name"], "order": t["default"]["order"], "plan": t["default"]["plan"]}
    n = 3000 if fmt.key == "test" else 10000
    jobs = []
    for i in range(len(teams)):
        for j in range(i + 1, len(teams)):
            for home in ("A", None, "B"):
                jobs.append({"id": f"{i}|{j}|{home}", "A": spec(teams[i]), "B": spec(teams[j]), "n": n, "seed": 900 + len(jobs),
                             "opts": {"country": "_default", "home": home}})
    res = run_jobs(fmt.export / "sim_params.json", jobs)
    acc = {"home": [], "neutral": [], "away": []}
    for jb in jobs:
        s = res[jb["id"]]["summary"]
        home = jb["opts"]["home"]
        for side, other in (("A", "B"), ("B", "A")):
            k = "neutral" if home is None else ("home" if home == side else "away")
            acc[k].append((s["p_" + side], s["p_draw"], (s["first"][side] or {}).get("inn1_mean")))
    m = lambda k, c: float(np.mean([r[c] for r in acc[k] if r[c] is not None]))
    return {"teams": [t["name"] for t in teams], "sims": n,
            "win": {k: m(k, 0) for k in acc}, "draw": {k: m(k, 1) for k in acc}, "bat_first_total": {k: m(k, 2) for k in acc}}


# %% what the model cannot see
def shock_card(key, sh):
    """The first models' two shocks, on a scoring axis and a wicket axis."""
    G = np.asarray(sh["G"])
    Sm, Si = np.asarray(sh["S_match"]), np.asarray(sh["S_inn"])
    per = 6 if key == "test" else 300   # runs per over (Test) or per 50 overs (ODI) for one SD
    unit = "runs per over" if key == "test" else "runs per 50 overs"
    if "S_side" in sh:   # held-out sizes from the walk-forward folds (static shock file)
        Ss, ins = np.asarray(sh["S_side"]), sh["insample"]["summary"]
        return {
            "note": (f"Sized on {sh['source']}. Both sides of a match share a pitch and weather (match shock); each side's "
                     "innings share what the ratings miss about that side (batting-side shock); each innings has its own (innings "
                     "shock). Each is drawn on a scoring axis and a wicket axis in every simulated match. Held-out residuals also "
                     "carry the error of ratings projected forward, which is what a forecast faces; in-sample sizes, used before "
                     "this build, were smaller and made the model too sure."),
            "rows": [["Match shock, scoring axis (SD, log-odds)", f"{np.sqrt(Sm[0, 0]):.3f} (about {np.sqrt(Sm[0, 0]) * G[0, 0] * per:+.2f} {unit})"],
                     ["Match shock, wicket axis (SD, log-odds)", f"{np.sqrt(Sm[1, 1]):.3f} (wicket rate x {np.exp(np.sqrt(Sm[1, 1])):.2f} at +1 SD)"],
                     ["Batting-side shock, scoring axis (SD)", f"{np.sqrt(Ss[0, 0]):.3f}"],
                     ["Batting-side shock, wicket axis (SD)", f"{np.sqrt(Ss[1, 1]):.3f} (wicket rate x {np.exp(np.sqrt(Ss[1, 1])):.2f} at +1 SD)"],
                     ["Innings shock, scoring axis (SD)", f"{np.sqrt(Si[0, 0]):.3f}"], ["Innings shock, wicket axis (SD)", f"{np.sqrt(Si[1, 1]):.3f}"],
                     ["In-sample estimate, no side shock (match scoring / match wicket / innings scoring / innings wicket SD)",
                      " / ".join(f"{ins[k]:.3f}" for k in ("match_sd_r", "match_sd_w", "inn_sd_r", "inn_sd_w"))
                      + f" from {sh['insample']['n_innings']} innings since 2019 (not used)"]],
            "file": sh.get("file")}
    return {
        "note": (f"Estimated on {sh['source']}: {sh['n_innings']} innings, {sh['n_pairs']} cross-team innings pairs. Both sides of a "
                 "match share a pitch and weather; the covariance of their residual runs and wickets sizes a match-level "
                 "shock on a scoring axis and a wicket axis, and what is left of an innings' residual variance after sampling "
                 "noise sizes an innings-level shock. Both are drawn in every simulated match. The fitted ground and season "
                 "terms absorb part of a match's conditions in-sample, so the match-level spread is if anything understated."),
        "rows": [["Match shock, scoring axis (SD, log-odds)", f"{np.sqrt(Sm[0, 0]):.3f} (about {np.sqrt(Sm[0, 0]) * G[0, 0] * per:+.2f} {unit})"],
                 ["Match shock, wicket axis (SD, log-odds)", f"{np.sqrt(Sm[1, 1]):.3f} (wicket rate x {np.exp(np.sqrt(Sm[1, 1])):.2f} at +1 SD)"],
                 ["Innings shock, scoring axis (SD)", f"{np.sqrt(Si[0, 0]):.3f}"], ["Innings shock, wicket axis (SD)", f"{np.sqrt(Si[1, 1]):.3f}"],
                 ["Share of the unexplained scoring variance that both sides share", f"{sh['C_match'][0][0] / max(sh['C_total'][0][0], 1e-12):.2f}"]]
        + ([["Same calculation on the walk-forward holdout (match scoring / match wicket / innings scoring / innings wicket SD)",
             " / ".join(f"{sh['holdout']['summary'][k]:.3f}" for k in ("match_sd_r", "match_sd_w", "inn_sd_r", "inn_sd_w"))
             + f" from {sh['holdout']['n_innings']} innings; noisier, and it includes the error of ratings projected forward"]]
           if sh.get("holdout") else [])}


def swing_card(MD, lam):
    """The swings a sized fit holds, which the simulator draws in every match."""
    return {"note": ("The model cannot see a pitch, the weather or a man's form on the day. The simulator draws a swing for each, in every match and on "
                     "every outcome at once. Sizes: the likelihood of whole matches played before 2019 (models/intl/swings.py), as standard "
                     "deviations of the log-odds of a wicket, a four and a six. What the fit does not know of a match's setting, a side and a man is "
                     "drawn on top."),
            "rows": [[f"{who[0].upper()}{who[1:]} ({how})", f"wicket {w}, four {b4}, six {b6}"] for who, how, w, b4, b6 in swing_rows(MD["priors"], lam)]}


# %% main


def main(key):
    fmt = FORMATS[key]
    f = load(key)
    with open(fmt.proc / "ratings.pkl", "rb") as fh:
        R = pickle.load(fh)
    H, lam = hyper(fmt)
    with open(fmt.proc / "model.pkl", "rb") as fh:
        MD = pickle.load(fh)
    used = {b[2] for b in MD["blocks"].values()} | {"rw", "rw_gs"}   # penalties this format's design uses
    sized = "priors" in lam     # every prior sized by marginal likelihood: no penalties to list, no rounds of tuning
    out = {"holdout": holdout(fmt, f, R["exs"]), "tuning": [] if sized else tuning(fmt),
           "adopted": f"half-life {H:g} years; " + (f"every prior sized by marginal likelihood (static/priors_{key}.json)" if sized else
                                                   "penalties " + ", ".join(f"{k} {v:g}" for k, v in sorted(lam.items()) if k in used)),
           "replay": replay(fmt, f), "shock": swing_card(MD, lam) if MD.get("swings") else shock_card(key, R["shock"])}
    he = home_edge(fmt)
    out["home"] = {
        "note": (f"{', '.join(he['teams'])} against each other in average conditions, {he['sims']:,} simulated matches a pairing "
                 "and setting: the same two XIs with one side at home, on neutral ground, and away."),
        "rows": [["Win probability at home / neutral / away", " / ".join(f"{100 * he['win'][k]:.1f}%" for k in ("home", "neutral", "away"))],
                 ["Total batting first at home / neutral / away", " / ".join(f"{he['bat_first_total'][k]:.0f}" for k in ("home", "neutral", "away"))]]
                + ([["Draw at home or away / neutral", f"{100 * he['draw']['home']:.1f}% / {100 * he['draw']['neutral']:.1f}%"]] if key == "test" else []),
        "values": he}
    if sized:
        out["confirmed"] = confirmed(key)
    wf = None if sized else walkforward(fmt)      # the snapshot is of the design published until December 29, 2026
    if sized or wf:
        out["replay"]["label"] = "in sample"
        out["replay"]["note"] = "In sample. " + out["replay"]["note"]
    if wf:   # Tests: the match-level evidence is the walk-forward backtest; the replay above is labelled in sample
        out["walkforward"] = dict(wf["outcomes"], note=wf["note"], written=wf["written"], entries=wf["entries"])
        if wf.get("market"):
            out["market"] = wf["market"]
    if key == "test":
        fl = json.loads((fmt.export / "sim_params.json").read_text())["flow"]
        out["flow"] = {"rows": [[f"Innings {k}: declared / all innings", f"{v['declared']} / {v['innings']} (model expects {v['expected']})"]
                                for k, v in fl["decl_rate"].items()]
                       + [["Follow-on enforced when available (since 2010)", f"{fl['follow_on']['enforced']} of {fl['follow_on']['n']}"],
                          ["Mean spell, pace / spin (overs)", " / ".join(f"{np.sum(np.cumprod(np.r_[1, 1 - np.array(h)])[:-1]):.1f}" for h in (fl["spell_hazard"]["pace"], fl["spell_hazard"]["spin"]))]]}

    def clean(x):
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return [clean(v) for v in x]
        if isinstance(x, (float, np.floating)):
            return None if not np.isfinite(x) else round(float(x), 5)
        if isinstance(x, (np.integer,)):
            return int(x)
        if isinstance(x, np.bool_):
            return bool(x)
        return x

    (fmt.export / "diagnostics.json").write_text(json.dumps(clean(out), separators=(",", ":")))
    rp = out["replay"]
    print(f"{key}: diagnostics replay matches={rp['matches']} brier={rp['brier']:.4f} (base rate {rp['brier_base_rate']:.4f})")
    for r in rp["rows"]:
        print(f"   {r['metric']}: real {r['actual']:.2f} sim {r['sim']:.2f}")
    print("   home edge", out["home"]["rows"])
    print("   PIT", [round(x, 3) for x in rp["pit"]])
    print("   win-prob fifths", [(c["bin"], c["n"], round(c["pred"], 3), round(c["obs"], 3)) for c in rp["result_calibration"]])


if __name__ == "__main__":
    for k in (sys.argv[1:] or ["odi", "test"]):
        main(k)
