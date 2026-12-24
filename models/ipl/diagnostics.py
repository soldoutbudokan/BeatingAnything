"""Diagnostics (not a backtest): held-out per-ball calibration and aggregate realism of the simulator."""
# %% imports
import json
import pickle

import numpy as np
import pandas as pd

from models.intl.diagnostics import swing_card
from models.ipl.config import CLASSES, EXPORT, PROC
from models.ipl.holdout import fold
from models.ipl.sim import Params

REPLAY_SEASONS = (2025, 2026)
REPLAY_SIMS = 400


# %% held-out calibration


def holdout_predictions():
    cache = PROC / "holdout_pred.parquet"
    if not cache.exists():
        from models.ipl import holdout
        holdout.main()
    return pd.read_parquet(cache)


def calibration(h, ex):
    res = {}
    for scope, d in (("all", h), ("ipl", h[h["comp"] == "IPL"])):
        y = d["y"].to_numpy()
        P = d[[f"p_{c}" for c in CLASSES]].to_numpy().astype(float)
        ll = float(-np.mean(np.log(np.clip(P[np.arange(len(y)), y], 1e-12, 1))))
        freq = np.bincount(y, minlength=len(CLASSES)) / len(y)
        ll_marg = float(-np.mean(np.log(freq[y])))
        cls = {}
        for k, c in enumerate(CLASSES):
            p = P[:, k]
            obs = (y == k).astype(float)
            q = np.unique(np.quantile(p, np.linspace(0, 1, 11)))
            b = np.clip(np.searchsorted(q, p, side="right") - 1, 0, len(q) - 2)
            g = pd.DataFrame({"b": b, "p": p, "o": obs}).groupby("b").agg(pred=("p", "mean"), obs=("o", "mean"), n=("o", "size"))
            cls[c] = {"mean_pred": float(p.mean()), "obs_rate": float(obs.mean()), "bins": g.reset_index(drop=True).to_dict(orient="list")}
        # expected vs actual runs per innings (sum over the real deliveries)
        exp_runs = (P[:, CLASSES.index("r1")] + 2 * P[:, CLASSES.index("r2")] + 3 * P[:, CLASSES.index("r3")]
                    + 4 * P[:, CLASSES.index("r4")] + 6 * P[:, CLASSES.index("r6")]
                    + P[:, 0] * ex["wide_mean"] + P[:, 1] * (1 + ex["nb_bat_mean"]) + P[:, 2] * ex["bye_mean"]
                    + P[:, 4] * ex["ro_runs_mean"])
        inn = pd.DataFrame({"k": d["match_id"].astype(str) + d["innings"].astype(str), "x": exp_runs,
                            "a": d["runs_total"].to_numpy(), "w": P[:, 3] + P[:, 4], "wa": np.isin(y, [3, 4])}).groupby("k").sum()
        res[scope] = {"n_balls": int(len(y)), "logloss": ll, "logloss_marginal": ll_marg,
                      "classes": cls, "innings_runs_expected": float(inn["x"].mean()), "innings_runs_actual": float(inn["a"].mean()),
                      "innings_wkts_expected": float(inn["w"].mean()), "innings_wkts_actual": float(inn["wa"].mean())}
    return res


# %% simulator replay of recent IPL seasons


def replay_insample(P):
    from models.ipl import replay as rp
    R = rp.run(P, REPLAY_SEASONS, n_sims=REPLAY_SIMS, seed=7)
    rows = rp.aggregate_rows(R)
    isim = R["ind_sim"]
    b = R["bat"]
    def ind_sim(x):
        r, o = x[:, 0], x[:, 1].astype(bool)
        return {"duck_pct": float(100 * np.mean(o & (r == 0))), "ge30_pct": float(100 * np.mean(r >= 30)),
                "ge50_pct": float(100 * np.mean(r >= 50)), "mean": float(r.mean())}
    # actual individual innings: batters who came to the crease
    f = pd.read_parquet(PROC / "frame.parquet", columns=["match_id", "innings", "batter", "non_striker", "runs_bat", "cls",
                                                         "player_out", "comp", "date", "reduced"])
    f = f[(f["comp"].astype(str) == "IPL") & (~f["reduced"]) & f["date"].dt.year.isin(REPLAY_SEASONS)]
    f = f[f["match_id"].isin(R["matches"]["match_id"])]
    acts = []
    for (mid, inn), g in f.groupby(["match_id", "innings"]):
        cls = g["cls"].astype(str)
        runs = g.assign(r=np.where(cls.isin(["r1", "r2", "r3", "r4", "r6", "noball", "runout"]), g["runs_bat"], 0)).groupby("batter")["r"].sum()
        outs = set(g["player_out"].astype(str)) - {""}
        for p in set(g["batter"]) | set(g["non_striker"]):
            acts.append((runs.get(p, 0), p in outs))
    iact = np.array(acts, float)
    M = R["matches"]
    hist = lambda x: np.histogram(x, bins=np.arange(80, 301, 10))[0]
    t1s = np.concatenate([a["sim_score"] for a in R["agg"] if a["innings"] == 1])
    return {"seasons": list(REPLAY_SEASONS), "matches": int(len(M)), "sims_per_match": REPLAY_SIMS, "rows": rows,
            "individual": {"sim": ind_sim(isim), "actual": ind_sim(iact), "n_actual": int(len(iact))},
            "t1_hist": {"edges": list(range(80, 301, 10)), "sim": (hist(t1s) / len(t1s)).tolist(),
                        "actual": (hist(M["t1_actual"]) / len(M)).tolist()},
            "players": rp.player_calibration(R), "phase": rp.phase_table(R), "match": rp.match_calibration(R)}


def main():
    P = Params.load()
    with open(PROC / "ratings.pkl", "rb") as fh:
        R = pickle.load(fh)
    h = holdout_predictions()
    cal = calibration(h, R["exs"])
    from models.ipl.fit import DEFAULT_LAM
    prev = json.loads((EXPORT / "diagnostics.json").read_text()) if (EXPORT / "diagnostics.json").exists() else {}

    def load_t(name):
        q = PROC / name
        if not q.exists():  # searches are not re-run on every build: keep the published rows
            k = "tuning" if name == "tuning.json" else "tuning_round" + name.split("_r")[1].split(".")[0]
            return prev.get(k, [])
        rows = json.loads(q.read_text())
        for r in rows:
            diff = {k: v for k, v in r["lam"].items() if DEFAULT_LAM.get(k) != v}
            r["label"] = f"half-life {r['half_life']}y" + ("; " + ", ".join(f"{k}={v:g}" for k, v in diff.items()) if diff else "; defaults") \
                + ("; fully converged" if r.get("tol", 1e-7) < 1e-7 else "")
        return rows
    tuning, tuning2 = load_t("tuning.json"), load_t("tuning_r2.json")
    tuning3, tuning4, tuning5 = load_t("tuning_r3.json"), load_t("tuning_r4.json"), load_t("tuning_r5.json")
    tuning6, tuning7 = load_t("tuning_r6.json"), load_t("tuning_r7.json")
    rep = replay_insample(P)
    from models.ipl import oos
    o = oos.main()
    F = fold()
    diag = {"holdout": {"cutoff": str(F.cut.date()), **cal},
            "tuning": [{k: r.get(k) for k in ("label", "half_life", "lam", "iters", "ll_all", "ll_ipl", "n_test", "n_ipl")} for r in tuning],
            "tuning_round2": [{k: r.get(k) for k in ("label", "half_life", "lam", "iters", "ll_all", "ll_ipl", "n_test", "n_ipl")} for r in tuning2],
            "tuning_round3": [{k: r.get(k) for k in ("label", "half_life", "lam", "iters", "ll_all", "ll_ipl", "n_test", "n_ipl")} for r in tuning3],
            "tuning_round4": [{k: r.get(k) for k in ("label", "half_life", "lam", "iters", "ll_all", "ll_ipl", "n_test", "n_ipl")} for r in tuning4],
            "tuning_round5": [{k: r.get(k) for k in ("label", "half_life", "lam", "iters", "ll_all", "ll_ipl", "n_test", "n_ipl")} for r in tuning5],
            "tuning_round6": [{k: r.get(k) for k in ("label", "half_life", "lam", "iters", "ll_all", "ll_ipl", "n_test", "n_ipl")} for r in tuning6],
            "tuning_round7": [{k: r.get(k) for k in ("label", "half_life", "lam", "iters", "ll_all", "ll_ipl", "n_test", "n_ipl")} for r in tuning7],
            "holdout_final": {"ll_all": cal["all"]["logloss"], "ll_ipl": cal["ipl"]["logloss"],
                              "note": f"final configuration fitted to convergence on data before {F.cut.date()}"},
            "replay": rep, "oos": o, "match_shock": R.get("match_shock")}
    if F.sized:             # its choices were made on 2015-18, not in these rounds, and its days swing in more ways than one
        with open(PROC / "model.pkl", "rb") as fh:
            m = pickle.load(fh)
        diag = {k: v for k, v in diag.items() if not k.startswith("tuning") and k != "match_shock"} | {"swings": swing_card(m, m["lam"])}
    from models.ipl import replay as rp
    Rm = rp.run(P, (2022, 2023, 2024, 2025, 2026), n_sims=300, seed=5)
    diag["replay"]["margin"] = {"seasons": [2022, 2023, 2024, 2025, 2026], "sims_per_match": 300, **rp.margin_table(Rm)}
    with open(PROC / "oos.pkl", "rb") as fh:
        diag["oos"]["margin"] = {"season": F.season, **rp.margin_table(pickle.load(fh)["R"])}
    (EXPORT / "diagnostics.json").write_text(json.dumps(diag, separators=(",", ":"), default=float))
    for r in rep["rows"]:
        print(f"{r['metric']:30s} sim {r['sim_mean']:7.2f} ({r['sim_sd']:5.1f})  actual {r['actual_mean']:7.2f} ({r['actual_sd']:5.1f})")
    print("individual", rep["individual"])
    print("phase", rep["phase"])
    print("holdout ll", cal["all"]["logloss"], cal["ipl"]["logloss"])


if __name__ == "__main__":
    main()
