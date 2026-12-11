"""Shared loaders and the clustered bootstrap for the breaks analysis (stream 3).

Everything is aggregated to one row per (match, batting side) first, so the bootstrap resamples matches and the
heavy ball frame is read once. Light: a few seconds per test on one core.
"""
# %% imports
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
PROC = ROOT / "data" / "processed" / "intl" / "test"
WF = Path("/tmp/claude-0/s/150086931710/scratchpad/wf")
CACHE = Path("/tmp/claude-0/s/150086931710/scratchpad/breaks")
CACHE.mkdir(parents=True, exist_ok=True)
HELDOUT = {"h2023a": "2023-01-01", "f2023": "2023-07-01", "h2024a": "2024-01-01", "f2024": "2024-07-01",
           "h2025a": "2025-01-01", "f2025": "2025-07-01", "h2026a": "2026-01-01", "h2026b": "2026-07-01"}
KEYS = ["match_id", "bat_team", "bowl_team"]
BALL_COLS = ["balls", "runs", "dis", "bwk", "pace_b", "spin_b", "pace_wk", "spin_wk", "lbw", "bowled", "bnd", "run13"]
RES_COLS = ["r_runs", "xr", "w", "xw", "wb_pace", "xwb_pace", "wb_spin", "xwb_spin"]


# %% ball frame -> (match, batting side) sums


def ball_agg():
    p = CACHE / "agg_balls.parquet"
    if p.exists():
        return pd.read_parquet(p)
    cols = ["match_id", "date", "country", "bat_team", "bowl_team", "bat_home", "bowl_home", "bowl_spin", "cls",
            "legal", "runs_total", "wicket_kind", "result"]
    f = pd.read_parquet(PROC / "frame.parquet", columns=cols)
    c = f["cls"].astype(str)
    spin = f["bowl_spin"].to_numpy()
    legal = f["legal"].to_numpy()
    wk = c == "wicket"
    d = pd.DataFrame({
        "balls": legal, "runs": f["runs_total"], "dis": c.isin(["wicket", "runout"]), "bwk": wk,
        "pace_b": legal & ~spin, "spin_b": legal & spin, "pace_wk": wk & ~spin, "spin_wk": wk & spin,
        "lbw": f["wicket_kind"].astype(str) == "lbw", "bowled": f["wicket_kind"].astype(str) == "bowled",
        "bnd": c.isin(["r4", "r6"]), "run13": c.isin(["r1", "r2", "r3"]),
    }).astype(float)
    for k in ["match_id", "bat_team", "bowl_team"]:
        d[k] = f[k].astype(str)
    a = d.groupby(KEYS, sort=False)[BALL_COLS].sum().reset_index()
    meta = f.groupby(["match_id", "bat_team"], observed=True).agg(
        date=("date", "first"), host=("country", "first"), bat_home=("bat_home", "first"),
        bowl_home=("bowl_home", "first"), result=("result", "first")).reset_index()
    meta["match_id"] = meta["match_id"].astype(str)
    meta["bat_team"] = meta["bat_team"].astype(str)
    meta["host"] = meta["host"].astype(str)
    a = a.merge(meta, on=["match_id", "bat_team"], how="left")
    a["draw"] = (a["result"].astype(str) == "draw").astype(float)
    a.to_parquet(p)
    return a


# %% residuals -> (match, batting side) sums


def _res_agg(r):
    spin = r["bowl_spin"].to_numpy()
    d = pd.DataFrame({"r_runs": r["runs_total"], "xr": r["xr"], "w": r["w"], "xw": r["xw"],
                      "wb_pace": r["w_b"] * ~spin, "xwb_pace": r["xw_b"] * ~spin,
                      "wb_spin": r["w_b"] * spin, "xwb_spin": r["xw_b"] * spin})
    for k in KEYS:
        d[k] = r[k].astype(str)
    return d.groupby(KEYS, sort=False)[RES_COLS].sum().reset_index()


def resid_agg(kind="insample"):
    """kind='insample': live model, resid_full_early (2016 to Mar 2024) + resid_full (Jul 2024 to Oct 2026).
    kind='heldout': each match from the latest fold whose cut-off precedes it (six to twelve months ahead)."""
    p = CACHE / f"agg_resid_{kind}.parquet"
    if p.exists():
        return pd.read_parquet(p)
    cols = KEYS + ["date", "bowl_spin", "runs_total", "xr", "w", "xw", "w_b", "xw_b"]
    if kind == "insample":
        parts = [_res_agg(pd.read_parquet(WF / f"resid_{t}.parquet", columns=cols)) for t in ("full_early", "full")]
        a = pd.concat(parts).groupby(KEYS, sort=False)[RES_COLS].sum().reset_index()
    else:
        parts = []
        for t, cut in HELDOUT.items():
            r = pd.read_parquet(WF / f"resid_{t}.parquet", columns=cols)
            g = _res_agg(r)
            g["cut"] = cut
            parts.append(g)
        a = pd.concat(parts).sort_values("cut").groupby(KEYS, sort=False).last().reset_index().drop(columns="cut")
    a.to_parquet(p)
    return a


def full_agg():
    """Ball sums with residual sums (in-sample and held-out, prefixed h_) joined; NaN where no residual."""
    a = ball_agg()
    r = resid_agg("insample")
    h = resid_agg("heldout").rename(columns={c: "h_" + c for c in RES_COLS})
    a = a.merge(r, on=KEYS, how="left").merge(h, on=KEYS, how="left")
    a["has_res"] = a["xr"].notna()
    a["has_ho"] = a["h_xr"].notna()
    return a.fillna({c: 0.0 for c in RES_COLS + ["h_" + c for c in RES_COLS]})


# %% selection


def select(a, spec):
    """Boolean mask over (match, batting side) rows for a target/control spec."""
    m = np.ones(len(a), bool)
    if spec is None:
        return m
    if "host" in spec:
        m &= a["host"].isin(spec["host"]).to_numpy()
    if "host_not" in spec:
        m &= ~a["host"].isin(spec["host_not"]).to_numpy()
    if "bat" in spec:
        m &= a["bat_team"].isin(spec["bat"]).to_numpy()
    if "bat_not" in spec:
        m &= ~a["bat_team"].isin(spec["bat_not"]).to_numpy()
    if spec.get("away_bat"):
        m &= a["bowl_home"].to_numpy().astype(bool)
    return m


def window(a, w):
    if w is None:
        return np.zeros(len(a), bool)
    return ((a["date"] >= pd.Timestamp(w[0])) & (a["date"] < pd.Timestamp(w[1]))).to_numpy().copy()


# %% measures on summed features


def _l(x, y):
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.log(np.asarray(x, float) / np.asarray(y, float))


def measure(name, s, pre=""):
    """s: dict of summed features (arrays over bootstrap draws or scalars). Prefix 'h_' for held-out residuals."""
    g = lambda k: s[pre + k] if (pre + k) in s else s[k]  # noqa: E731
    if name == "log_rpw":
        return _l(s["runs"], s["dis"])
    if name == "log_rr":
        return _l(s["runs"], s["balls"])
    if name == "log_wr_pace":
        return _l(s["pace_wk"], s["pace_b"])
    if name == "log_wr_spin":
        return _l(s["spin_wk"], s["spin_b"])
    if name == "log_pace_vs_spin":
        return _l(s["pace_wk"], s["pace_b"]) - _l(s["spin_wk"], s["spin_b"])
    if name == "log_lbw_vs_bowled":
        return _l(s["lbw"], s["bowled"])
    if name == "log_bnd_vs_run":
        return _l(s["bnd"], s["run13"])
    if name == "draw_share":
        return np.asarray(s["draw"], float) / np.asarray(s["n"], float)
    if name == "home_edge":
        return _l(s["H_runs"], s["H_dis"]) - _l(s["A_runs"], s["A_dis"])
    if name == "lbw_home_vs_away":   # home bowlers bowl to the away batting side (A rows)
        return _l(s["A_lbw"], s["A_bowled"]) - _l(s["H_lbw"], s["H_bowled"])
    # residual measures
    if name == "r_log_rpw":
        return _l(g("r_runs"), g("xr")) - _l(g("w"), g("xw"))
    if name == "r_log_rr":
        return _l(g("r_runs"), g("xr"))
    if name == "r_log_wr_pace":
        return _l(g("wb_pace"), g("xwb_pace"))
    if name == "r_log_wr_spin":
        return _l(g("wb_spin"), g("xwb_spin"))
    if name == "r_log_pace_vs_spin":
        return _l(g("wb_pace"), g("xwb_pace")) - _l(g("wb_spin"), g("xwb_spin"))
    if name in ("r_home_edge", "pak_uae_edge_resid"):
        return (_l(g("H_r_runs"), g("H_xr")) - _l(g("H_w"), g("H_xw"))) - \
               (_l(g("A_r_runs"), g("A_xr")) - _l(g("A_w"), g("A_xw")))
    raise KeyError(name)


RESID_OF = {"log_rpw": "r_log_rpw", "log_rr": "r_log_rr", "log_wr_pace": "r_log_wr_pace",
            "log_wr_spin": "r_log_wr_spin", "log_pace_vs_spin": "r_log_pace_vs_spin", "home_edge": "r_home_edge",
            "pak_uae_edge_resid": "pak_uae_edge_resid"}


# %% per-match feature matrix and the clustered bootstrap


FEATS = BALL_COLS + RES_COLS + ["h_" + c for c in RES_COLS]


def match_matrix(a, mask, split=None):
    """Sum features per match over rows in mask. Adds n (1 per match) and draw (match drawn). With split=(H, A)
    boolean masks, also adds H_* and A_* feature sums for the home-edge style measures."""
    sub = a[mask]
    g = sub.groupby("match_id", sort=True)
    out = g[FEATS].sum()
    out["n"] = 1.0
    out["draw"] = g["draw"].max()
    if split is not None:
        H, A = split
        for tag, mm in (("H_", H), ("A_", A)):
            s2 = a[mask & mm].groupby("match_id")[FEATS].sum().add_prefix(tag)
            out = out.join(s2, how="left")
    return out.fillna(0.0)


def side_split(a, mode="home"):
    if mode == "home":
        return a["bat_home"].to_numpy().astype(bool), a["bowl_home"].to_numpy().astype(bool)
    if mode == "pak":
        return (a["bat_team"] == "Pakistan").to_numpy(), (a["bowl_team"] == "Pakistan").to_numpy()
    raise KeyError(mode)


def boot_sums(M, idx):
    """Sum rows of M (DataFrame) over bootstrap index matrix idx [B, n] -> dict of arrays [B]. idx None: point."""
    X = M.to_numpy()
    if idx is None:
        tot = X.sum(0)[None, :]
    else:
        tot = np.stack([X[i].sum(0) for i in idx])
    return {c: tot[:, j] for j, c in enumerate(M.columns)}


def draws(n, B, rng):
    return None if B == 0 else rng.integers(0, n, size=(B, n))


def did(a, h, meas, B=1000, seed=0, resid_kind=None):
    """Difference in differences of measure `meas` for hypothesis h. Returns dict(est, se, z, n...).
    resid_kind: None (raw), 'in' (in-sample residual), 'ho' (held-out residual, post window level only)."""
    rng = np.random.default_rng(seed)
    split = side_split(a, "pak" if meas == "pak_uae_edge_resid" else "home") \
        if meas in ("home_edge", "lbw_home_vs_away", "r_home_edge", "pak_uae_edge_resid") else None
    base = np.ones(len(a), bool)
    if resid_kind == "in":
        base &= a["has_res"].to_numpy()
    if resid_kind == "ho":
        base &= a["has_ho"].to_numpy()
    pre_w = window(a, h["pre"])
    if h.get("post2"):
        pre_w |= window(a, h["post2"])
    post_w = window(a, h["post"])
    tgt = select(a, h["target"]) & base
    ctl = select(a, h["control"]) & base if h["control"] is not None else None
    pref = "h_" if resid_kind == "ho" else ""
    # every period resamples its matches once; target and control share the draw (a match can hold both)
    out = {}
    per = {}
    for pname, w in (("pre", pre_w), ("post", post_w)):
        if not w.any() or (resid_kind == "ho" and pname == "pre"):
            continue
        ids = np.sort(a.loc[w & (tgt | (ctl if ctl is not None else False)), "match_id"].unique())
        if len(ids) == 0:
            continue
        Mt = match_matrix(a, w & tgt, split).reindex(ids).fillna(0.0)
        Mc = match_matrix(a, w & ctl, split).reindex(ids).fillna(0.0) if ctl is not None else None
        ix = draws(len(ids), B, rng)
        vt0 = measure(meas, boot_sums(Mt, None), pref)[0]
        vt = measure(meas, boot_sums(Mt, ix), pref)
        vc0 = measure(meas, boot_sums(Mc, None), pref)[0] if Mc is not None else 0.0
        vc = measure(meas, boot_sums(Mc, ix), pref) if Mc is not None else 0.0
        per[pname] = (vt0 - vc0, vt - vc)
        out[f"n_{pname}_t"] = int((Mt["n"] * (Mt["balls"] > 0)).sum())
        out[f"n_{pname}_c"] = int((Mc["n"] * (Mc["balls"] > 0)).sum()) if Mc is not None else 0
        out[f"{pname}_t"] = float(vt0)
        out[f"{pname}_c"] = float(vc0) if Mc is not None else None
    if "post" not in per:
        return dict(est=np.nan, se=np.nan, z=np.nan, **out)
    if "pre" in per:
        est = per["post"][0] - per["pre"][0]
        bs = per["post"][1] - per["pre"][1]
    else:
        est, bs = per["post"]
    bs = np.asarray(bs, float)
    bs = bs[np.isfinite(bs)]
    se = float(np.std(bs, ddof=1)) if len(bs) > 10 else np.nan
    return dict(est=float(est), se=se, z=float(est / se) if se and se > 0 else np.nan, **out)
