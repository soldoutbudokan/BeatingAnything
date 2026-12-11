"""Named model variants: hyper-parameter overrides and design switches applied to the adopted configuration.

A spec is a dict with any of
    half_life   float, replaces the adopted half-life (years)
    lam         {penalty key: value}; a value of None removes the key, which switches an optional block off
                (build_design turns optional blocks on by the presence of their penalty key)
    fmt         {Fmt field: value} applied to the fold's test format record (e.g. pool_since)
    maxiter     optimiser iterations (default 600, as the baseline folds)
    warm        variant whose fit of the same fold starts the optimiser (default "baseline"; None = cold)
    note        free text
Later streams add their variants here, or pass a spec as JSON on the command line.
"""
# %% imports
import json

# the adopted settings when the baseline folds were fitted (static/hyper_test.json, December 2026), pinned so a
# later change to the adopted file cannot silently change what "baseline" means
BASE_HALF_LIFE = 14.0
BASE_LAM = dict(l0=1.0, cov=2.0, cell=30.0, comp=5.0, cs=200.0, rw=3000, gs=20.0, venue=300.0, venue2=600.0, bat=40.0,
                bat_split=100.0, bat_type=150.0, bowl=100.0, bowl_split=100.0, team=30, sit=3.0, xf=2.0)

VARIANTS = {
    "baseline": {"note": "adopted static/hyper_test.json; fold fits imported from the scratch walk-forward", "warm": None},
    "baseline_warm": {"note": "baseline refitted warm from the previous fold's baseline fit (warm-start check)", "warm": None},
}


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
    """(half-life, penalties) for a spec: the pinned baseline settings with the spec's overrides."""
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
    return json.dumps({"half_life": H, "lam": lam, "fmt": spec.get("fmt") or {}}, sort_keys=True)
