"""Collect the test, robustness, exploratory and heavy-tail results into models/intl/static/breaks_test.json.

Verdict rule (declared in hypotheses.py): 'holds' if Holm-adjusted one-sided p < 0.05; 'weak' if the unadjusted
one-sided p < 0.05 only; 'fails' otherwise. 'model_misses' is true when the live model's in-sample or held-out
residual on the primary measure moves the same way with |z| >= 1.96.
Usage: python -m models.intl.breaks.write_json   (after test_breaks, robustness, explore, heavytail)
"""
# %% imports
import json

import numpy as np

from models.intl.breaks.common import CACHE, ROOT
from models.intl.breaks.hypotheses import H, NOT_TESTED

# model terms each break touches, and the term recommended (see the report's specification section)
TERMS = {
    "H01": (["cs", "cs_spin"], "none of its own; heavy-tailed (Huber) cs walk"),
    "H02": (["cs"], "none"),
    "H03": (["gs"], "none"),
    "H04": (["ha"], "none"),
    "H05": (["ha"], "none"),
    "H06": (["gs"], "none"),
    "H07": (["gs"], "none"),
    "H08": (["gs"], "none"),
    "H09": (["gs"], "none"),
    "H10": (["ha"], "home edge on a yearly random walk (ha x year)"),
    "H11": (["cs_spin"], "host policy step: India x spin from 2021-02-01 (or Huber cs_spin walk)"),
    "H12": (["cs"], "none (underpowered)"),
    "H13": (["cs_spin", "cs"], "host policy step: Pakistan x spin from 2024-10-15"),
    "H14": (["cs"], "none"),
    "H15": (["bat_team"], "team regime step: England batting from 2022-06-02"),
    "H16": (["bat_team"], "team x season walk on batting (light), no named step"),
    "H17": (["bat_team", "bowl_team"], "none"),
    "H18": (["ha"], "none"),
    "H19": (["cs"], "none (one-season ball batch; did not persist into 2026)"),
}


# %% build


def fnum(x):
    return None if x is None or (isinstance(x, float) and not np.isfinite(x)) else round(float(x), 4)


def run():
    tests = json.loads((CACHE / "tests.json").read_text())
    rob = json.loads((CACHE / "robust.json").read_text())
    expl = json.loads((CACHE / "explore.json").read_text())
    ht = json.loads((CACHE / "heavytail.json").read_text())
    hd = {h["id"]: h for h in H}
    out = []
    for t in tests:
        h = hd[t["id"]]
        e = h["expect"]
        verdict = "holds" if t["p_holm"] < 0.05 else ("weak" if t["p_dir"] < 0.05 else "fails")
        ri, ro = t.get("resid_in", {}), t.get("resid_ho_post", {})
        miss = any(np.isfinite(r.get("z", np.nan)) and r["z"] * e >= 1.96 for r in (ri, ro))
        terms, rec = TERMS[t["id"]]
        out.append(dict(
            id=t["id"], name=h["name"], date=h["date"], scope=h["scope"], source=h["source"],
            affected_terms=terms, recommended_term=rec, measure=h["primary"], expected_sign=e,
            windows=dict(pre=h["pre"], post=h["post"], post2=h.get("post2")),
            effect=fnum(t["raw"]["est"]), se=fnum(t["raw"]["se"]), z=fnum(t["raw"]["z"]),
            p_one_sided=fnum(t["p_dir"]), p_holm=fnum(t["p_holm"]),
            n_matches=dict(pre_target=t["raw"].get("n_pre_t"), post_target=t["raw"].get("n_post_t")),
            secondary={k: dict(effect=fnum(v["est"]), se=fnum(v["se"])) for k, v in t["secondary"].items()},
            resid_insample=dict(effect=fnum(ri.get("est")), se=fnum(ri.get("se"))) if ri else None,
            resid_heldout_post_level=dict(effect=fnum(ro.get("est")), se=fnum(ro.get("se"))) if ro else None,
            robustness={k: dict(effect=fnum(v["est"]), se=fnum(v["se"])) for k, v in rob.get(t["id"], {}).items()},
            verdict=verdict, model_misses=bool(miss)))
    doc = dict(
        written="2026-12-11",
        note="Effects are log-scale differences in differences (target minus control, post minus pre) unless the "
             "measure is draw_share. SEs: bootstrap over matches. Residuals are the live model's (in-sample 2016-"
             "2026; held-out = six to twelve months after each walk-forward cut-off).",
        hypotheses=out,
        not_tested=NOT_TESTED,
        exploratory=[dict(family=x["family"], seq=x["seq"], measure=x["measure"], effect=fnum(x["effect"]),
                          z=fnum(x["z"]), split_after=x["split_after"], split_before=x["split_before"],
                          p_perm=fnum(x["p_perm"]), p_bonferroni=fnum(x["p_bonf"]))
                     for x in expl if x["p_perm"] < 0.06],
        heavy_tail=[dict(measure=x["measure"], n_steps=x["n_steps"], tau=fnum(x["tau"]),
                         observed=x["observed"], null_mean=x["null_mean"], p=x["p"], largest=x["largest"][:4])
                    for x in ht],
    )
    p = ROOT / "models" / "intl" / "static" / "breaks_test.json"
    p.write_text(json.dumps(doc, indent=1))
    for o in out:
        print(o["id"], o["verdict"], o["model_misses"], o["effect"], o["se"])


if __name__ == "__main__":
    run()
