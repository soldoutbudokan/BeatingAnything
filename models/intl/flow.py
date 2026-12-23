"""Match flow for Tests: when captains declare, when they enforce the follow-on, and how long spells last.

Small logistic models on over-end states; the simulator evaluates them with the coefficients exported here.
"""
# %% imports
import json

import numpy as np
import pandas as pd

from models.intl.config import FORMATS

SINCE = "2010-01-01"           # for the follow-on and the spells; declarations are few, so they are read off every Test there is
MAX_SPELL = 25
MEN = ("nineties", "hundred", "fell")          # a man at the crease near a hundred (or two), or just past it; a wicket in the over
FACTS = {1: ("one", "score", "score400", "score550", "wickets", "overs", "left") + MEN,
         2: ("one", "lead", "lead0", "wickets", "overs", "left") + MEN,
         3: ("one", "lead", "lead200", "wickets", "left", "asked", "easy") + MEN}


# %% declarations
def over_states(f):
    """State at the start of every over (= the end of the one before) of innings 1-3, and each innings' closing state, as two tables."""
    f = f[f["inn"] <= 3].reset_index(drop=True)
    first = f[f["legal_before"] % 6 == 0].drop_duplicates(["match_id", "inn", "over"])
    last = f.drop_duplicates(["match_id", "inn"], keep="last")
    out = f["cls"].astype(str).isin(["wicket", "runout"]).to_numpy()
    began = first.set_index(["match_id", "inn", "over"])["wkts_before"]        # wickets down as each over began

    def partner(x):
        """The runs the man at the other end had made by then."""
        a = pd.DataFrame({"t": f.index, "man": f["batter"].astype(str), "key": f["match_id"].astype(str) + "|" + f["inn"].astype(str),
                          "runs": f["brun_before"].to_numpy(float) + f["runs_bat"].to_numpy(float)})
        q = pd.DataFrame({"t": x.index, "man": x["non_striker"].astype(str), "key": x["match_id"].astype(str) + "|" + x["inn"].astype(str)})
        return pd.merge_asof(q, a, on="t", by=["key", "man"], allow_exact_matches=False)["runs"].fillna(0.0).to_numpy()

    def table(x, end):
        r, w = (x["runs_total"].to_numpy(), out[x.index].astype(int)) if end else (0, 0)
        over = pd.MultiIndex.from_arrays([x["match_id"], x["inn"], x["over"] - (0 if end else 1)])        # the one just bowled
        at = began.reindex(over).fillna(0).to_numpy()
        return pd.DataFrame({"match_id": x["match_id"].to_numpy(), "inn": x["inn"].to_numpy(), "score": x["score_before"].to_numpy() + r,
                             "lead": x["lead_before"].to_numpy() + r, "wk": x["wkts_before"].to_numpy() + w,
                             "ov": x["over"].to_numpy() + (1.0 if end else 0.0),
                             "rem": np.maximum(x["rem_ov"].to_numpy() - (1.0 / 6 if end else 0.0), 0.5),
                             "r1": np.where(w == 1, 0.0, x["brun_before"].to_numpy(float) + (x["runs_bat"].to_numpy(float) if end else 0.0)),
                             "r2": partner(x), "fell": (x["wkts_before"].to_numpy() + w > at).astype(float), "y": int(end)})
    return table(first[first["over"] >= 1], False), table(last, True)


def decl_facts(inn, score, lead, wk, ov, rem, r1, r2, fell):
    """What the declaration model goes by, in the order of FACTS (mirrored in sim.js: declFacts). wk: wickets down; ov: overs of the innings;
    rem: overs left in the match; r1, r2: runs of the two men in; fell: a wicket in the over just bowled. Numbers or arrays."""
    near = lambda r: (r % 100 >= 85) & (r > 80)
    past = lambda r: (r % 100 < 6) & (r >= 100)
    rate = np.clip(lead / np.maximum(rem - 2, 1), 0, 12)          # what the other side would need an over; two overs go on the change
    q = {"one": 1.0, "score": score / 100, "score400": np.maximum(score - 400, 0) / 100, "score550": np.maximum(score - 550, 0) / 100,
         "lead": lead / 100, "lead0": np.maximum(lead, 0) / 100, "lead200": np.maximum(lead - 200, 0) / 100, "wickets": wk, "overs": ov / 50,
         "left": rem / 90, "asked": np.clip(rate - 3, 0, 4), "easy": np.maximum(3 - rate, 0),
         "nineties": near(r1) | near(r2), "hundred": past(r1) | past(r2), "fell": fell}
    n = np.broadcast(score, lead, wk, ov, rem, r1, r2, fell).shape
    return np.stack([np.broadcast_to(np.asarray(q[k], float), n) for k in FACTS[inn]], -1)


def logistic_fit(X, y, C):
    """Ridge logistic regression in standard units (the constant is free). Returns the coefficients on the facts as they are."""
    from sklearn.linear_model import LogisticRegression
    mu, sd = X.mean(0), X.std(0)
    keep = sd > 1e-9
    clf = LogisticRegression(C=C, max_iter=5000).fit((X[:, keep] - mu[keep]) / sd[keep], y)
    b = np.zeros(X.shape[1])
    b[keep] = clf.coef_[0] / sd[keep]
    b[0] = clf.intercept_[0] - (b[keep] * mu[keep]).sum()
    return b


def declarations(f, declared, C=10.0):
    """f: deliveries; declared: {(match, innings)} closed by the captain. The chance at the end of an over that he closes the innings: the weights
    of FACTS by innings, and what they add up to. In the third innings only a side in front is asked."""
    s, e = over_states(f)
    d = pd.concat([s, e[[(a, b) in declared for a, b in zip(e["match_id"], e["inn"])]]], ignore_index=True)
    d = d[(d["inn"] < 3) | (d["lead"] > 0)]
    out, rate = {}, {}
    for inn in (1, 2, 3):
        q = d[d["inn"] == inn]
        X, y = decl_facts(inn, *(q[c].to_numpy(float) for c in ("score", "lead", "wk", "ov", "rem", "r1", "r2", "fell"))), q["y"].to_numpy()
        b = logistic_fit(X, y, C)
        out[str(inn)] = {k: round(float(v), 4) for k, v in zip(FACTS[inn], b)}
        rate[str(inn)] = {"innings": int(q["match_id"].nunique()), "declared": int(y.sum()), "expected": round(float((1 / (1 + np.exp(-X @ b))).sum()), 1)}
    return out, rate


# %% all of it
def fit(key="test"):
    from sklearn.linear_model import LogisticRegression
    fmt = FORMATS[key]
    f = pd.read_parquet(fmt.proc / "frame.parquet",
                        columns=["match_id", "date", "inn", "over", "legal_before", "score_before", "lead_before", "wkts_before", "runs_total",
                                 "runs_bat", "brun_before", "batter", "non_striker", "cls", "rem_ov", "bowler", "bowl_spin", "legal"])
    m = pd.read_parquet(fmt.proc / "matches.parquet")
    declared = {(r.match_id, x["inn"]) for r in m.itertuples() for x in json.loads(r.innings) if x.get("declared")}
    out = {}
    out["declare"], out["decl_rate"] = declarations(f, declared)
    f = f[f["date"] >= SINCE]
    m = m[m["date"] >= SINCE]
    # ---- follow-on: sides 200+ ahead after both first innings
    rows = []
    for r in m.itertuples():
        inns = json.loads(r.innings)
        if len(inns) < 3:
            continue
        lead = inns[0]["runs"] - inns[1]["runs"]
        if lead < 200 or inns[1]["team"] == inns[0]["team"]:
            continue
        used = (inns[0]["legal"] + inns[1]["legal"]) / 6.0
        avail = f.loc[f["match_id"] == r.match_id, "rem_ov"]
        rem = float(avail.iloc[0]) - used if len(avail) else 450 - used
        rows.append(((lead - 200) / 100.0, inns[1]["legal"] / 300.0, rem / 90.0, int(inns[2]["team"] == inns[1]["team"])))
    fo = np.array(rows)
    clf = LogisticRegression(C=1.0, max_iter=2000).fit(fo[:, :3], fo[:, 3])
    out["follow_on"] = {"coef": [round(float(clf.intercept_[0]), 4)] + [round(float(c), 4) for c in clf.coef_[0]],
                        "n": int(len(fo)), "enforced": int(fo[:, 3].sum()), "min_lead": 200}
    # ---- spell lengths: chance a spell ends after its L-th over, pace and spin
    ob = f[f["legal"]].drop_duplicates(["match_id", "inn", "over"])[["match_id", "inn", "over", "bowler", "bowl_spin"]]
    ob = ob.sort_values(["match_id", "inn", "over"]).reset_index(drop=True)
    grp = ob.groupby(["match_id", "inn"], sort=False)
    prev2 = grp["bowler"].shift(2)
    next2 = grp["bowler"].shift(-2)
    cont = (prev2 == ob["bowler"]).to_numpy()
    L = np.ones(len(ob), int)
    key_ = (ob["match_id"].astype(str) + "|" + ob["inn"].astype(str)).to_numpy()
    for i in range(2, len(ob)):
        if cont[i] and key_[i] == key_[i - 2]:
            L[i] = L[i - 2] + 1
    known = next2.notna().to_numpy() & (ob["over"].to_numpy() % 80 < 78)   # the new ball ends spells for another reason
    ended = (next2 != ob["bowler"]).to_numpy()
    haz = {}
    for nm, sp in (("pace", False), ("spin", True)):
        sel = known & (ob["bowl_spin"].to_numpy() == sp)
        h = []
        for k in range(1, MAX_SPELL + 1):
            at = sel & (np.minimum(L, MAX_SPELL) == k)
            h.append(round(float((ended[at].sum() + 1.0) / (at.sum() + 2.0)), 4))
        haz[nm] = h
    out["spell_hazard"] = haz
    return out


if __name__ == "__main__":
    print(json.dumps(fit(), indent=1))
