"""Named model variants: hyper-parameter overrides and design switches applied to the adopted configuration.

A spec is a dict with any of
    half_life   float, replaces the adopted half-life (years)
    lam         {penalty key: value}; a value of None removes the key, which switches an optional block off
                (build_design turns optional blocks on by the presence of their penalty key)
    terms       the terms of a fit with sized priors, in place of lam; `priors` names the file with the sizes, `more` holds
                settings that are not penalties
    fmt         {Fmt field: value} applied to the fold's test format record (e.g. pool_since)
    maxiter     optimiser iterations (default 600, as the baseline folds)
    warm        variant whose fit of the same fold starts the optimiser (default "baseline"; None = cold)
    fit_from    variant whose fold fits are reused as they are (no refit): only the ratings and simulator
                parameters are rebuilt, with this spec's fmt settings (fitting.rate_fold)
    note        free text
Later streams add their variants here, or pass a spec as JSON on the command line.
"""
# %% imports
import json

from models.intl.config import STATIC, file_stamp, sized

# the adopted settings when the baseline folds were fitted (static/hyper_test.json, December 2026), pinned so a
# later change to the adopted file cannot silently change what "baseline" means
BASE_HALF_LIFE = 14.0
BASE_LAM = dict(l0=1.0, cov=2.0, cell=30.0, comp=5.0, cs=200.0, rw=3000, gs=20.0, venue=300.0, venue2=600.0, bat=40.0,
                bat_split=100.0, bat_type=150.0, bowl=100.0, bowl_split=100.0, team=30, sit=3.0, xf=2.0)

VARIANTS = {
    "baseline": {"note": "adopted static/hyper_test.json; fold fits imported from the scratch walk-forward", "warm": None},
    "baseline_warm": {"note": "baseline refitted warm from the previous fold's baseline fit (warm-start check)", "warm": None},
}


# %% stream 8: memory and breaks (reports/cricket-test-memory-breaks-2026-12-11.md)
# Screen folds, named before any fit: f2023, h2024a, h2025a. The other five folds are scored only for finalists.
SCREEN_FOLDS = ["f2023", "h2024a", "h2025a"]
PLAYER_KEYS = ("bat", "bat_split", "bat_type", "bowl", "bowl_split")
# effective-sample ratio of a half-life against 14 years (sum of row weights at the h2025a cut-off): the penalties
# that keep the prior's weight against the data when the half-life is cut
EFF = {3.0: 0.32, 5.0: 0.52, 8.0: 0.74}


def rescaled(H, keys=PLAYER_KEYS + ("rw", "cs")):
    """Penalty overrides that scale the player ridges and the host-season walk by the effective-sample ratio."""
    return {k: round(BASE_LAM[k] * EFF[H], 1) for k in keys}


def _v(note, half_life=None, warm="baseline", **lam):
    out = {"note": note, "warm": warm, "lam": lam, "maxiter": 300}   # warm fits are within ~1 nat of converged by 300
    if half_life:
        out["half_life"] = half_life
    return out


VARIANTS.update({
    # B. memory
    "hl8": _v("half-life 8 years, penalties as adopted", 8.0),
    "hl5": _v("half-life 5 years, penalties as adopted", 5.0),
    "hl5_s": _v("half-life 5 years; player ridges and host-season walk scaled by 0.52", 5.0, **rescaled(5.0)),
    "hl3_s": _v("half-life 3 years; player ridges and host-season walk scaled by 0.32", 3.0, **rescaled(3.0)),
    "recent3": _v("half-life 14 plus a player shift over the last 3 years (a second, shorter memory for players)",
                  bat_recent=40.0, bowl_recent=100.0, recent_yrs=3.0),
})


# %% resolve
def get(name, spec=None):
    """The spec of a named variant (or the one given), as a plain dict."""
    if spec is None:
        if name not in VARIANTS:
            raise KeyError(f"unknown variant {name!r}: add it to VARIANTS or pass a spec")
        spec = VARIANTS[name]
    if isinstance(spec, str):
        spec = json.loads(spec)
    return dict(spec)


def hyper_of(spec):
    """(half-life, penalties) for a spec: the pinned baseline settings with the spec's overrides, or its own list of terms."""
    if spec.get("terms"):
        return float(spec["half_life"]), sized(spec["terms"], spec["priors"], **spec.get("more", {}))
    H, lam = BASE_HALF_LIFE, dict(BASE_LAM)
    for k, v in (spec.get("lam") or {}).items():
        if v is None:
            lam.pop(k, None)
        else:
            lam[k] = v
    return float(spec.get("half_life") or H), lam


def fingerprint(spec):
    """The parts of a spec that change a fit (cache key check)."""
    H, lam = hyper_of(spec)
    return json.dumps({"half_life": H, "lam": lam, "fmt": spec.get("fmt") or {}, **sizes_stamp(lam), **({"narrow": spec["narrow"]} if spec.get("narrow") else {})}, sort_keys=True)


def sizes_stamp(lam):
    """What tells one file of sizes from another under the same name (static/priors_<name>.json); nothing for a fit with plain ridges."""
    if not lam.get("priors"):
        return {}
    p = STATIC / f"priors_{lam['priors']}.json"
    return {"sizes": file_stamp(p) if p.exists() else None}


def stack(base, note, **lam):
    """A variant on top of another: the base's half-life and penalties plus the given ones, warm from the base's
    fit of the same fold."""
    b = VARIANTS[base]
    return {"note": note, "warm": base, "maxiter": 300, "half_life": b.get("half_life"), "lam": dict(b.get("lam") or {}, **lam)}


# C. breaks, stacked in the order of the breaks report on the memory setting that passed the screen (hl8)
VARIANTS.update({
    "hl8_ha": stack("hl8", "hl8 + home edge on a yearly random walk (rw_ha 1000) in place of the single edge", rw_ha=1000.0),
})
VARIANTS.update({   # C1 failed the screen, so C2 and C3 stack on hl8 directly
    "hl8_hub": stack("hl8", "hl8 + Huber host-season walk (knee 0.05 on each class logit)", huber_cs=0.05),
    "hl8_st": stack("hl8", "hl8 + named steps from breaks_test.json: England batting from 2022-06-02 (ridge 3), "
                    "Pakistan pitches from 2024-10-15 (all balls and spin, ridge 5)", step_H15=3.0, step_H13=5.0),
    "hl8_ha10k": stack("hl8", "hl8 + home edge walk, stiffer (rw_ha 10000)", rw_ha=10000.0),
})
VARIANTS.update({   # at the hl8 solution host-season steps have median 0.002, 90th percentile 0.007: a 0.05 knee never bites
    "hl8_hub5": stack("hl8", "hl8 + Huber host-season walk, knee 0.005 (about the 85th percentile of fitted steps)", huber_cs=0.005),
})
VARIANTS.update({   # C4, last: team x year walk on batting and bowling (stream 7 does the same outside the fit)
    "hl8_ts": stack("hl8", "hl8 + team x year walk on batting and bowling (first year ridge 30, walk 3000)", ts=30.0, rw_ts=3000.0),
})


# %% stream 10: what the published Test build uses (reports/cricket-test-integration-2026-12-12.md)
# The baseline fits as they are, ratings rebuilt with the debutant prior for unrated batters and the blended subtype
# for unrated bowlers. Shock sizes are a simulator edit: models.intl.uncertainty.sizing:edit_lofo (or edit_strict).
VARIANTS.update({
    "adopted": {"note": "baseline fits; debutant batting prior; unrated bowlers get a blended real subtype (sub_unrated)",
                "fit_from": "baseline", "warm": None, "fmt": {"debut_prior": "bat", "sub_unrated": True}},
    # control for the debutant prior: the same rebuild without it (the cached baseline f2025 ratings used a narrower
    # rated pool than the harness builds, so baseline:unc_fix_lofo is not a clean control on that fold)
    "adopted_nodebut": {"note": "as adopted, without the debutant batting prior", "fit_from": "baseline", "warm": None,
                        "fmt": {"sub_unrated": True}},
})


# %% 22 December 2026 (reports/cricket-sized-declaration-2026-12-28.md, part C)
# Every prior sized by marginal likelihood on deliveries before 2019 (static/priors_test.json) with the swings of a match, a side in it, an
# innings and a man's own day in the fit; records outside the format; newcomers of both kinds priced from the men who came before them.
VARIANTS.update({
    "sized": {"note": "sized priors, records outside the format, the terms of 22 December", "warm": None, "half_life": 9.0, "priors": "test",
              "terms": ("l0", "lv", "cov", "cell", "comp", "cs", "rw", "gs", "venue", "venue2", "bat", "bat_split", "bat_type", "bowl", "bowl_split",
                        "team", "sit", "xf", "exp_x", "dom", "own", "wk", "since", "pair", "farm", "had", "mark", "fresh", "stumps", "setup", "toss", "rm",
                        "rs", "ri", "rl", "rst", "rls", "rsh", "rbat", "rbowl", "rsp"),
              "more": {"stage_overs": 20, "short_overs": 5, "fade": 5.0}, "narrow": {"bat": 0.85},
              "fmt": {"debut_prior": "both", "sub_unrated": True, "captain": True}},
})
