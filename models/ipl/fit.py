"""Joint penalised multinomial logit: context baseline + league/season/venue + batter/bowler effects.

Every term is an additive logit offset on 10 outcome classes (r0 = dot ball is the reference), so the
fitted model is a set of compact lookup tables the browser simulator can evaluate.
"""
# %% imports
import json
import time

import numba as nb
import numpy as np
import pandas as pd
import scipy.sparse as sp
from scipy.optimize import minimize

from models.ipl.config import CLASSES, FRAME, K, PROC, REF, TIERS
from models.ipl.prep import AGE_LABELS, SUBTYPES, EARLY_BF, EXP_LABELS

KM = K - 1
FREE = [k for k in range(K) if k != REF]

# %% numba kernels


@nb.njit(parallel=True, fastmath=True)
def _xw(indptr, indices, data, W, out):
    n = indptr.shape[0] - 1
    k = W.shape[1]
    for i in nb.prange(n):
        for c in range(k):
            out[i, c] = 0.0
        for jj in range(indptr[i], indptr[i + 1]):
            j = indices[jj]
            v = data[jj]
            for c in range(k):
                out[i, c] += v * W[j, c]


@nb.njit(parallel=True, fastmath=True)
def _xtg(indptr, indices, data, G, out):
    p = indptr.shape[0] - 1
    k = G.shape[1]
    for j in nb.prange(p):
        for c in range(k):
            out[j, c] = 0.0
        for ii in range(indptr[j], indptr[j + 1]):
            i = indices[ii]
            v = data[ii]
            for c in range(k):
                out[j, c] += v * G[i, c]


@nb.njit(parallel=True, fastmath=True)
def _xtg_rows(indptr, indices, data, G, copies):
    """copies[0] <- X' G for X by rows: every thread adds up a stretch of the deliveries in a copy of its own (as many as `copies` holds).
    Reads the deliveries in order, and shares the work evenly where a few columns hold most of X (`_xtg` leaves those to one thread)."""
    n, (parts, p, k) = indptr.shape[0] - 1, copies.shape
    for t in nb.prange(parts):
        o = copies[t]
        o[:] = 0.0
        for i in range(n * t // parts, n * (t + 1) // parts):
            for jj in range(indptr[i], indptr[i + 1]):
                j = indices[jj]
                v = data[jj]
                for c in range(k):
                    o[j, c] += v * G[i, c]
    if parts > 1:
        for j in nb.prange(p):
            for t in range(1, parts):
                for c in range(k):
                    copies[0, j, c] += copies[t, j, c]


@nb.njit(parallel=True, fastmath=True)
def _softmax_grad(eta, y, w, ref, G, H, want_h):
    """eta: n x (K-1) free logits. Writes G = w*(P-Y) (free classes), returns weighted NLL."""
    n, km = eta.shape
    loss = np.zeros(n)
    for i in nb.prange(n):
        m = 0.0
        for c in range(km):
            if eta[i, c] > m:
                m = eta[i, c]
        s = np.exp(-m)
        for c in range(km):
            s += np.exp(eta[i, c] - m)
        yi = y[i]
        lse = m + np.log(s)
        for c in range(km):
            p = np.exp(eta[i, c] - lse)
            cls = c if c < ref else c + 1
            G[i, c] = w[i] * (p - (1.0 if cls == yi else 0.0))
            if want_h:
                H[i, c] = w[i] * p * (1 - p)
        if yi == ref:
            loss[i] = w[i] * lse
        else:
            cc = yi if yi < ref else yi - 1
            loss[i] = w[i] * (lse - eta[i, cc])
    return loss.sum()


def probs_from_eta(eta):
    full = np.insert(eta, REF, 0.0, axis=1)
    full -= full.max(axis=1, keepdims=True)
    e = np.exp(full)
    return e / e.sum(axis=1, keepdims=True)


# %% design matrix


class Design:
    """Column registry: block name -> (offset, labels, penalty key)."""

    def __init__(self):
        self.blocks = {}
        self.p = 0

    def add(self, name, labels, pen):
        self.blocks[name] = (self.p, list(labels), pen)
        self.p += len(labels)

    def off(self, name):
        return self.blocks[name][0]


TYPES6 = ["pace_R", "pace_L", "OB", "LB", "SLA", "SLW"]  # reliable bowling-type labels for matchup splits
PAIR_MIN = 24  # batter x bowler pairs need this many deliveries in the fitting data to get a head-to-head term


def design_opts(f, lam):
    """Optional blocks are switched on by the presence of their penalty key in lam. Settings with sized priors are those of the newer design
    (models/ipl/design.py), which takes them whole."""
    if lam.get("priors"):
        years = f["date"].dt.year
        ends = f["date"].groupby(f["comp_season"].astype(str)).max().dt.strftime("%Y-%m-%d").to_dict()
        return {"lam": lam, "years": sorted(years.astype(str).unique()), "ends": ends}
    o = {k: True for k in ("bat_type", "bowl_arch", "day", "wear", "toss", "pair", "cs_i2", "chase_w", "chase_hi", "cs_rw")
         if k in lam}
    if "pair" in lam:
        key = f["batter"].astype(str) + "|" + f["bowler"].astype(str)
        c = key.value_counts()
        o["pairs"] = np.sort(c.index[c >= PAIR_MIN].to_numpy())
    return o


def rw_pairs(blocks):
    """(previous, current) coefficient rows of consecutive seasons of the same league in the season blocks.
    Labels are sorted, so a league's seasons are contiguous and in time order."""
    o, labels, _ = blocks["cs"]
    comp_of = [c.split("|")[0] for c in labels]
    i = np.array([k for k in range(1, len(labels)) if comp_of[k] == comp_of[k - 1]], dtype=np.int64)
    prev, cur = [o + i - 1], [o + i]
    if "cs_ph" in blocks:
        op = blocks["cs_ph"][0]
        for k in (0, 1):
            prev.append(op + 2 * (i - 1) + k)
            cur.append(op + 2 * i + k)
    return np.concatenate(prev), np.concatenate(cur)


def build_design(f, cov, players_bat, players_bowl, venues, comps, comp_seasons, opts=None):
    """Returns design (registry) and COO pieces for the frame f."""
    opts = opts or {}
    if "lam" in opts:
        from models.ipl.design import build
        return build(f, cov, players_bat, players_bowl, venues, comps, comp_seasons, opts)
    D = Design()
    n = len(f)
    inn = f["innings"].to_numpy().astype(np.int64) - 1
    ov = f["over"].to_numpy().astype(np.int64)
    ph = f["phase"].to_numpy().astype(np.int64)
    wk = f["wk_b"].to_numpy().astype(np.int64)
    bfb = f["bf_b"].to_numpy().astype(np.int64)
    rrr = f["rrr_b"].to_numpy().astype(np.int64)
    rows, cols, vals = [], [], []
    ar = np.arange(n, dtype=np.int64)

    def put(name, idx, mask=None, v=None):
        o = D.off(name)
        if mask is None:
            mask = np.ones(n, bool)
        mask = mask & (idx >= 0)
        rows.append(ar[mask])
        cols.append(o + idx[mask])
        vals.append(np.ones(mask.sum(), np.float32) if v is None else v[mask].astype(np.float32))

    D.add("io", [f"i{i+1}_o{o+1}" for i in range(2) for o in range(20)], "l0")
    put("io", inn * 20 + ov)
    D.add("ipw", [f"i{i+1}_p{p}_w{w}" for i in range(2) for p in range(3) for w in range(8)], "l0")
    put("ipw", inn * 24 + ph * 8 + wk)
    D.add("cell", [f"i{i+1}_o{o+1}_w{w}" for i in range(2) for o in range(20) for w in range(8)], "cell")
    put("cell", inn * 160 + ov * 8 + wk)
    D.add("bf", [f"p{p}_bf{b}" for p in range(3) for b in range(9)], "l0")
    put("bf", ph * 9 + bfb)
    D.add("chase", [f"p{p}_rrr{r}" for p in range(3) for r in range(8)], "l0")
    put("chase", np.where(rrr >= 0, ph * 8 + rrr, -1))
    if opts.get("chase_hi"):
        # finer resolution inside the open-ended 17+ required-rate bucket: 20-24 and 24+ vs 17-20, by phase
        rr = f["rrr"].to_numpy()
        hb = np.where(rr >= 24, 1, np.where(rr >= 20, 0, -1))
        D.add("chase_hi", [f"p{p}_{b}" for p in range(3) for b in ("rrr20-24", "rrr24+")], "chase_hi")
        put("chase_hi", np.where((rrr >= 0) & (hb >= 0), ph * 2 + hb, -1))
    if opts.get("chase_w"):
        # chase pressure x wickets in hand (1-3, 4-6, 7-10): shrunk deviations from the phase x rrr table
        wih = 10 - f["wkts_before"].to_numpy().astype(np.int64)
        wb3 = np.select([wih <= 3, wih <= 6], [0, 1], 2)
        D.add("chase_w", [f"p{p}_rrr{r}_wih{w}" for p in range(3) for r in range(8) for w in range(3)], "chase_w")
        put("chase_w", np.where(rrr >= 0, (ph * 8 + rrr) * 3 + wb3, -1))
    sub = f["bowl_subtype"].astype(str).map({s: i for i, s in enumerate(SUBTYPES)}).to_numpy().astype(np.int64)
    lhb = (f["bat_hand"].astype(str) == "L").to_numpy()
    D.add("sub", SUBTYPES, "l0")
    put("sub", sub)
    D.add("sub_lhb", [s + "_vsLHB" for s in SUBTYPES], "l0")
    put("sub_lhb", sub, mask=lhb)
    D.add("sub_ph", [f"{s}_p{p}" for s in SUBTYPES for p in range(3)], "cov")
    put("sub_ph", np.where(ph != 1, sub * 3 + ph, -1))  # middle overs are the reference phase
    cmap = {c: i for i, c in enumerate(comps)}
    D.add("comp", comps, "comp")
    put("comp", f["comp"].astype(str).map(cmap).fillna(-1).to_numpy().astype(np.int64))
    csmap = {c: i for i, c in enumerate(comp_seasons)}
    cs_key = "cs_rw" if opts.get("cs_rw") else "cs"  # cs_rw: random-walk prior across a league's seasons (see Fitter)
    D.add("cs", comp_seasons, cs_key)
    csi = f["comp_season"].astype(str).map(csmap).fillna(-1).to_numpy().astype(np.int64)
    put("cs", csi)
    # phase-specific league and league-season environment (e.g. the post-2023 IPL powerplay surge)
    ci = f["comp"].astype(str).map(cmap).fillna(-1).to_numpy().astype(np.int64)
    D.add("comp_ph", [f"{c}_p{p}" for c in comps for p in (0, 2)], "comp")
    put("comp_ph", np.where((ci >= 0) & (ph != 1), ci * 2 + (ph == 2), -1))
    D.add("cs_ph", [f"{c}_p{p}" for c in comp_seasons for p in (0, 2)], cs_key)
    put("cs_ph", np.where((csi >= 0) & (ph != 1), csi * 2 + (ph == 2), -1))
    if opts.get("cs_i2"):
        # league-season x 2nd innings (the chasing edge varies by season)
        D.add("cs_i2", comp_seasons, "cs_i2")
        put("cs_i2", np.where(inn == 1, csi, -1))
    if opts.get("cs_ph_inn", False):  # tested: worse on the forward holdout (see method.md), off
        # league-season x phase x innings deviations (batting-first and chasing sides pace their innings differently)
        D.add("cs_ph_inn", [f"{c}_i{i + 1}_p{p}" for c in comp_seasons for i in range(2) for p in (0, 1, 2)], "cs")
        put("cs_ph_inn", np.where(csi >= 0, csi * 6 + inn * 3 + ph, -1))
    vmap = {v: i for i, v in enumerate(venues)}
    vi = f["venue"].astype(str).map(vmap).fillna(-1).to_numpy().astype(np.int64)
    D.add("venue", venues, "venue")
    put("venue", vi)
    D.add("venue_i2", venues, "venue2")
    put("venue_i2", vi, mask=inn == 1)
    D.add("venue_spin", venues, "venue2")
    put("venue_spin", vi, mask=f["bowl_spin"].to_numpy())
    # hierarchical prior covariates
    roles_bat = ["open", "top", "middle", "lower"]
    roles_bowl = ["pace_part", "pace_reg", "pace_front", "spin_part", "spin_reg", "spin_front"]
    bat_ids = f["batter"].to_numpy()
    bowl_ids = f["bowler"].to_numpy()
    rb = cov["role_bat"].reindex(bat_ids).map({r: i for i, r in enumerate(roles_bat)}).fillna(3).to_numpy().astype(np.int64)
    rw = cov["role_bowl"].reindex(bowl_ids).map({r: i for i, r in enumerate(roles_bowl)}).fillna(0).to_numpy().astype(np.int64)
    D.add("bat_role", roles_bat, "cov")
    put("bat_role", rb)
    D.add("bowl_role", roles_bowl, "cov")
    put("bowl_role", rw)
    # experience prior, separately by role (a 20-ball opener is not a 20-ball tail-ender)
    ne = len(EXP_LABELS)
    eb = f["exp_bat_row"].to_numpy().astype(np.int64)    # experience at the time of the delivery
    ew = f["exp_bowl_row"].to_numpy().astype(np.int64)
    D.add("bat_exp", [f"{r}_{e}" for r in roles_bat for e in EXP_LABELS], "cov")
    put("bat_exp", rb * ne + eb)
    D.add("bowl_exp", [f"{r}_{e}" for r in roles_bowl for e in EXP_LABELS], "cov")
    put("bowl_exp", rw * ne + ew)
    # age curves (age at the delivery): batting; bowling separately for pace and spin
    na = len(AGE_LABELS)
    D.add("bat_age", AGE_LABELS, "cov")
    put("bat_age", f["age_bat_b"].to_numpy().astype(np.int64))
    spin_row = f["bowl_spin"].to_numpy().astype(np.int64)
    D.add("bowl_age", [f"{g}_{a}" for g in ("pace", "spin") for a in AGE_LABELS], "cov")
    put("bowl_age", spin_row * na + f["age_bowl_b"].to_numpy().astype(np.int64))
    D.add("bat_tier", TIERS, "cov")
    D.add("bowl_tier", TIERS, "cov")
    tb = cov[["bat_tier_" + t for t in TIERS]].reindex(bat_ids).fillna(0).to_numpy()
    tw = cov[["bowl_tier_" + t for t in TIERS]].reindex(bowl_ids).fillna(0).to_numpy()
    for t in range(len(TIERS)):
        if t == 0:
            continue  # ipl share is the reference
        put("bat_tier", np.full(n, t), mask=tb[:, t] > 0, v=tb[:, t])
        put("bowl_tier", np.full(n, t), mask=tw[:, t] > 0, v=tw[:, t])
    # players
    bmap = pd.Series(np.arange(len(players_bat)), index=players_bat)
    wmap = pd.Series(np.arange(len(players_bowl)), index=players_bowl)
    bi = bmap.reindex(bat_ids).fillna(-1).to_numpy().astype(np.int64)
    wi = wmap.reindex(bowl_ids).fillna(-1).to_numpy().astype(np.int64)
    D.add("bat", players_bat, "bat")
    put("bat", bi)
    for s, m in [("bat_pp", ph == 0), ("bat_death", ph == 2), ("bat_spin", f["bowl_spin"].to_numpy()),
                 ("bat_early", f["bf_before"].to_numpy() < EARLY_BF)]:
        D.add(s, players_bat, "bat_split")
        put(s, bi, mask=m)
    D.add("bowl", players_bowl, "bowl")
    put("bowl", wi)
    for s, m in [("bowl_pp", ph == 0), ("bowl_death", ph == 2), ("bowl_lhb", lhb)]:
        D.add(s, players_bowl, "bowl_split")
        put(s, wi, mask=m)
    # ---- optional matchup / conditions blocks
    if opts.get("bat_type"):
        ti = f["bowl_subtype"].astype(str).map({t: i for i, t in enumerate(TYPES6)}).fillna(-1).to_numpy().astype(np.int64)
        D.add("bat_type", [f"{p}_{t}" for p in players_bat for t in TYPES6], "bat_type")
        put("bat_type", np.where((bi >= 0) & (ti >= 0), bi * 6 + ti, -1))
    if opts.get("bowl_arch"):
        lowerish = cov["role_bat"].reindex(bat_ids).isin(["middle", "lower"]).to_numpy()
        D.add("bowl_arch", players_bowl, "bowl_arch")
        put("bowl_arch", wi, mask=lowerish)
    if opts.get("day"):
        dy = f["day"].to_numpy().astype(bool)
        D.add("day", ["day", "day_i2"], "l0")
        put("day", np.where(dy, inn, -1))
    if opts.get("wear"):
        wb = f["wear_b"].to_numpy().astype(np.int64)
        spn = f["bowl_spin"].to_numpy().astype(np.int64)
        D.add("wear", ["wear1", "wear2", "wear1_spin", "wear2_spin"], "l0")
        put("wear", np.where(wb > 0, wb - 1, -1))
        put("wear", np.where((wb > 0) & (spn == 1), wb + 1, -1))
    if opts.get("toss"):
        tb = f["toss_bat"].to_numpy().astype(bool)
        D.add("toss", ["tossbat_i1", "tossbat_i2"], "l0")
        put("toss", np.where(tb, inn, -1))
    if opts.get("pair"):
        pairs = pd.Index(opts["pairs"])
        key = (f["batter"].astype(str) + "|" + f["bowler"].astype(str)).to_numpy()
        pi = pairs.get_indexer(key).astype(np.int64)
        D.add("pair", list(pairs), "pair")
        put("pair", pi)
    r = np.concatenate(rows)
    c = np.concatenate(cols)
    v = np.concatenate(vals)
    X = sp.csr_matrix((v, (r, c)), shape=(n, D.p), dtype=np.float32)
    return D, X


# %% fitter


def scaled_lbfgs(fitr, W0, p, maxiter, tol, maxcor=20):
    """Minimise a fitter's loss over W / s, s the inverse root of its Hessian's diagonal at W0. Returns (W, scipy's result)."""
    fitr.W = np.zeros((p, KM)) if W0 is None else np.asarray(W0, float).reshape(p, KM)
    s = 1.0 / np.sqrt(fitr.hessian_diag())

    def fg(z):
        loss, g = fitr.fg((z.reshape(p, KM) * s).ravel())
        return loss, (g.reshape(p, KM) * s).ravel()
    res = minimize(fg, (fitr.W / s).ravel(), jac=True, method="L-BFGS-B", options=dict(maxiter=maxiter, maxcor=maxcor, ftol=tol, gtol=1e-6))
    return res.x.reshape(p, KM) * s, res


class Fitter:
    def __init__(self, X, y, w, D, lam):
        self.X, self._Xc = X.tocsr(), None
        self.y = y.astype(np.int64)
        self.w = w.astype(np.float64)
        self.D = D
        self.n, self.p = X.shape
        pen = np.zeros((self.p, KM))
        for name, (o, labels, key) in D.blocks.items():
            pen[o:o + len(labels)] = lam[key]
        # optional extra shrinkage of batters' dismissal coefficients (wicket, run out classes)
        mult = lam.get("bat_wkt_mult", 1.0)
        if mult != 1.0:
            cols = [FREE.index(CLASSES.index("wicket")), FREE.index(CLASSES.index("runout"))]
            for name in ("bat", "bat_pp", "bat_death", "bat_spin", "bat_early"):
                o, labels, _ = D.blocks[name]
                pen[o:o + len(labels), cols] *= mult
        # random-walk season environment: a league's first season keeps the ridge penalty (toward the league
        # level); every later season is penalised on its difference from the previous season instead. A plain
        # ridge shrinks each season toward the league's long-run mean and under-fits a trending run environment.
        self.rw = None
        if D.blocks["cs"][2] == "cs_rw":
            prev, cur = rw_pairs(D.blocks)
            pen[cur] = 0.0
            self.rw = (prev, cur, float(lam["cs_rw"]))
        self.pen = pen
        self.eta = np.zeros((self.n, KM))
        self.G = np.zeros((self.n, KM))
        self.Hb = np.zeros((1, 1))
        self.gW = np.zeros((self.p, KM))
        self.nit = 0

    @property
    def Xc(self):
        """The design by columns, made when it is first asked for."""
        if self._Xc is None:
            self._Xc = self.X.tocsc()
        return self._Xc

    def fg(self, theta):
        W = theta.reshape(self.p, KM)
        X = self.X
        _xw(X.indptr, X.indices, X.data, W, self.eta)
        loss = _softmax_grad(self.eta, self.y, self.w, REF, self.G, self.Hb, False)
        Xc = self.Xc
        _xtg(Xc.indptr, Xc.indices, Xc.data, self.G, self.gW)
        loss += 0.5 * np.sum(self.pen * W * W)
        g = self.gW + self.pen * W
        if self.rw is not None:
            prev, cur, l = self.rw
            d = W[cur] - W[prev]
            loss += 0.5 * l * np.sum(d * d)
            np.add.at(g, cur, l * d)
            np.add.at(g, prev, -l * d)
        self.nit += 1
        return loss, g.ravel()

    def fit(self, W0=None, maxiter=400, tol=1e-7, checkpoint=None, every=50, scaled=False):
        """scaled: search in units of each coefficient's own curvature at W0. Same minimum, a quarter of the steps from cold."""
        if scaled:
            self.W, z = scaled_lbfgs(self, W0, self.p, maxiter, tol)
            self.res = z
            return self.W
        th0 = np.zeros(self.p * KM) if W0 is None else W0.ravel()
        it = [0]
        def cb(xk):
            it[0] += 1
            if checkpoint is not None and it[0] % every == 0:
                tmp = str(checkpoint) + ".tmp.npy"
                np.save(tmp, xk.reshape(self.p, KM))
                import os
                os.replace(tmp, str(checkpoint))
        res = minimize(self.fg, th0, jac=True, method="L-BFGS-B", callback=cb,
                       options=dict(maxiter=maxiter, maxcor=15, ftol=tol, gtol=1e-6))
        self.W = res.x.reshape(self.p, KM)
        self.res = res
        return self.W

    def hessian_diag(self):
        """Diagonal of the penalised Hessian -> Laplace posterior SDs."""
        X = self.X
        _xw(X.indptr, X.indices, X.data, self.W, self.eta)
        H = np.zeros((self.n, KM))
        _softmax_grad(self.eta, self.y, self.w, REF, self.G, H, True)
        Xc = self.Xc.copy()
        Xc.data = Xc.data ** 2
        hd = np.zeros((self.p, KM))
        _xtg(Xc.indptr, Xc.indices, Xc.data, H, hd)
        hd = hd + self.pen
        if self.rw is not None:
            prev, cur, l = self.rw
            np.add.at(hd, cur, l)
            np.add.at(hd, prev, l)
        return hd


def predict_eta(X, W):
    if X.shape[1] != len(W):        # the loop below does not look: it would read past the end
        raise ValueError(f"a design of {X.shape[1]} columns for {len(W)} rows of coefficients: not the design of this fit")
    X = X.tocsr()
    eta = np.zeros((X.shape[0], KM))
    _xw(X.indptr, X.indices, X.data, W, eta)
    return eta


def logloss(X, y, W):
    P = probs_from_eta(predict_eta(X, W))
    return float(-np.mean(np.log(np.clip(P[np.arange(len(y)), y], 1e-12, 1))))


# %% data prep helpers


def load():
    f = pd.read_parquet(FRAME)
    f = f[~f["reduced"]].reset_index(drop=True)
    cov = pd.read_parquet(PROC / "covariates.parquet")
    return f, cov


def indices(f):
    players_bat = np.sort(f["batter"].unique())
    players_bowl = np.sort(f["bowler"].unique())
    venues = sorted(f["venue"].astype(str).unique())
    comps = sorted(c for c in f["comp"].astype(str).unique() if c != "IPL")
    comp_seasons = sorted(f["comp_season"].astype(str).unique())
    return players_bat, players_bowl, venues, comps, comp_seasons


def weights(dates, ref_date, half_life_years):
    age = (ref_date - dates).dt.days.to_numpy() / 365.25
    return np.power(0.5, np.clip(age, 0, None) / half_life_years)


DEFAULT_LAM = dict(l0=1.0, cov=2.0, cell=30.0, comp=2.0, cs=200.0, venue=300.0, venue2=600.0,
                   bat=150.0, bat_split=400.0, bowl=150.0, bowl_split=400.0)


def fit_model(f, cov, lam, half_life, ref_date, maxiter=400, idx=None, verbose=False, tol=1e-7, checkpoint=None, start=None):
    """lam: the penalties, or with "priors" the terms of the newer design and the file of static/ that has their sizes (models/intl/priors.py);
    such a fit also has `given`, `sizes` and `doubt`, and `frame`, its deliveries. start: (coefficients, blocks) of a like fit to begin from."""
    idx = idx or indices(f)
    sized = bool(lam.get("priors"))
    if sized:                                # there the IPL is a league like the others
        idx = (*idx[:3], sorted({*idx[3], "IPL"}), idx[4])
    w = weights(f["date"], ref_date, half_life)
    keep = w > 0.01
    fk = f[keep].reset_index(drop=True)
    opts = design_opts(fk, lam)
    D, X = build_design(fk, cov, *idx, opts=opts)
    if sized:
        from models.intl.fit import make_fitter
        fitr = make_fitter(X, fk["y"].to_numpy(), w[keep], D, lam)
        fitr.frame, checkpoint = fk, None    # it takes minutes: nothing to save on the way
    else:
        fitr = Fitter(X, fk["y"].to_numpy(), w[keep], D, lam)
    fitr.opts = opts
    t = time.time()
    W0 = None
    if checkpoint is not None:
        import os
        if os.path.exists(str(checkpoint)):
            W0 = np.load(str(checkpoint))
            if W0.shape != (D.p, KM):
                W0 = None
    if start is not None:
        from models.intl.backtest.warm import warm_start
        W0 = warm_start(*start, D.blocks, D.p)[0]
    fitr.fit(W0=W0, maxiter=maxiter, tol=tol, checkpoint=checkpoint)
    if verbose:
        print(f"fit n={len(fk):,} p={D.p:,} iters={fitr.res.nit} {time.time()-t:.0f}s loss={fitr.res.fun:.1f}")
    return fitr, D, idx


if __name__ == "__main__":
    f, cov = load()
    ref = f["date"].max()
    fitr, D, idx = fit_model(f, cov, DEFAULT_LAM, 2.5, ref, maxiter=60, verbose=True)
