"""Priors of the ball model, sized from the training deliveries alone.

    python -m models.intl.priors test size3crease y2015 [--rounds 8] [--probes 4] [--start FILE] [--hold]
    python -m models.intl.priors test size3crease h2019a --doubt          (what a fit with that run's sizes does not know)
    python -m models.intl.priors test size3crease h2019a --publish        (that run's sizes into static/priors_test.json, for the build)

A coefficient row holds ten log-odds against a dot ball (wide ... six), one per outcome. Every block of rows (batters, grounds, a host's
years, ...) is taken as draws from one normal distribution with mean zero, and the ridge on the block is the inverse of that distribution's
covariance: a full 10 x 10 matrix, so a man's fours tell the fit something about his sixes. A random walk has such a matrix for its steps.

The covariances are the ones that make the training data most likely (Laplace approximation). Each round fits the model, reads off what the
data say of every row and how surely, and gives each block the covariance under which those rows are most likely (see `resize`), until the
sizes stay where they are. No held-out ball is read, so there is nothing to tune: how much to believe a batter, a ground or a year comes out
of the data. The model needs an overall level of its own (lam["lv"]): with every block drawn to zero, the base rates would end up in one of
them and pass for its spread.

This holds only with the swings that a match, a side's batting in it, an innings, or a man's own innings share in the fit (fit.RANDOM).
Without them the balls of an innings pass for independent, and whole sides, grounds and years look far better known than they are. A forecast
of one ball knows no swing, so `marginal` then fits the match situation again without them. Their own sizes come from whole matches
(models/intl/swings.py); --hold leaves them as they stand in FILE.

What a fit does not know (`doubt`) goes with its sizes: deliveries fade by a half-life, so every fit rests on about as many as the last, and
from 2015 to 2018 it stayed the same within a few hundredths. It takes long to work out, so it is done once and kept beside the sizes.

Files: data/processed/intl/backtest/priors_<format>_<variant>_<fold>.json, {part: covariance} (every round's beside it, .r1.json and so on),
a .csv with every round's table, and doubt_<format>_<variant>_<fold>.json.
"""
# %% imports
import argparse
import json
import pickle
import time
from pathlib import Path

import numba as nb
import numpy as np
import pandas as pd
from scipy.optimize import minimize

from models.intl.config import CLASSES, STATIC
from models.intl.fit import DISMISSED, EXTRAS, RANDOM, RW_BLOCKS, RWFitter, predict_eta, rw_walk
from models.ipl.fit import FREE, REF, _softmax_grad, _xtg, _xw

# what a ball's rates owe to the state of the match and to the kind of men facing each other, not to who or where they are
SITUATION = ("level", "io", "ipw", "cell", "bf", "wk", "rbf", "chase", "chase_w", "ev", "spin_ov", "rules", "since", "pair", "farm", "had", "mark", "fresh", "stumps", "mo",
             "mo_spin", "lead3", "setup", "pos12", "need4", "rr4", "spell", "tail", "sub", "sub_lhb", "sub_ph", "bat_role", "bowl_role")
KM = len(FREE)
NAMES = [CLASSES[k] for k in FREE]
GROUPS = [[k for k in range(KM) if k not in DISMISSED and k not in EXTRAS], DISMISSED, EXTRAS]   # runs, dismissals, extras
OWN = 8.0               # rows' worth of belief that a block's outcomes move apart from one another, and as far as others of their kind
FEW = 5                 # a part of fewer rows keeps the size it is given
SMALL, LARGE = 1e-3, 5.0   # bounds of a standard deviation, in log-odds


# %% curvature of the multinomial likelihood
@nb.njit(parallel=True, fastmath=True)
def _curve(P, w, V):
    """V <- w * (P * V - P * sum(P * V)), row by row."""
    n, k = P.shape
    for i in nb.prange(n):
        s = 0.0
        for j in range(k):
            V[i, j] *= P[i, j]
            s += V[i, j]
        for j in range(k):
            V[i, j] = w[i] * (V[i, j] - P[i, j] * s)


@nb.njit(parallel=True, fastmath=True)
def _column_curve(indptr, indices, data, P, w, out):
    """out[j]: the k x k curvature of one row of coefficients, sum over its deliveries of w x^2 (diag(p) - p p')."""
    k = P.shape[1]
    for j in nb.prange(indptr.shape[0] - 1):
        for a in range(k):
            for b in range(k):
                out[j, a, b] = 0.0
        for ii in range(indptr[j], indptr[j + 1]):
            i = indices[ii]
            v = w[i] * data[ii] * data[ii]
            for a in range(k):
                q = v * P[i, a]
                out[j, a, a] += q
                for b in range(a + 1):
                    out[j, a, b] -= q * P[i, b]
        for a in range(k):
            for b in range(a):
                out[j, b, a] = out[j, a, b]


@nb.njit(parallel=True, fastmath=True)
def _lift(P, indptr, indices, data, V, out):
    """out[i] <- what averaging over its rows, normal with covariance V[row] each, adds to delivery i's log-odds of every outcome:
    half of the sum over the rows of x^2 (V[k, k] - 2 sum_a V[k, a] p_a), the mean of a lognormal but for what all outcomes share."""
    n, k = P.shape
    for i in nb.prange(n):
        for a in range(k):
            out[i, a] = 0.0
        for ii in range(indptr[i], indptr[i + 1]):
            r = indices[ii]
            v = 0.5 * data[ii] * data[ii]
            for a in range(k):
                s = 0.0
                for b in range(k):
                    s += V[r, a, b] * P[i, b]
                out[i, a] += v * (V[r, a, a] - 2.0 * s)


# %% the fitter
class Part:
    """Rows that share a prior: a block's ridge rows, or the steps of its walk (prev: the row each one steps from, -1 for zero).

    s: how much a row counts, the mean weight of its deliveries for a swing (an old match holds its swing down as loosely as it pulls on
    the rest). It multiplies the inverse covariance."""

    def __init__(self, name, ix, prev, s, cov):
        self.name, self.ix, self.prev, self.s = name, ix, prev, s
        self.set(cov)
        if prev is not None:
            self.on = np.flatnonzero(prev >= 0)
            self.from_ = prev[self.on]

    def set(self, cov):
        self.cov = 0.5 * (cov + cov.T)
        self.prec = np.linalg.inv(self.cov)

    def of(self, W):
        V = W[self.ix]                                          # a copy
        if self.prev is not None:
            V[self.on] -= W[self.from_]
        return V

    def add(self, G, V):
        """G += the transpose of `of`, applied to V. Rows are distinct inside a part."""
        G[self.ix] += V
        if self.prev is not None:
            G[self.from_] -= V[self.on]


class PriorFitter(RWFitter):
    """RWFitter whose parts have a covariance across the outcomes each. Parts without one in `priors` start from the penalties in lam.

    known: what a fit with these sizes does not know, if that has been worked out (`load_doubt`)."""

    known = None

    def __init__(self, X, y, w, D, lam, priors=None):
        super().__init__(X, y, w, D, lam)
        assert self.hub is None, "a Huber walk has no normal prior"
        self.D, self.lam, self.parts, self.lift = D, lam, [], None
        prev, cur, _, blk = rw_walk(D.blocks)
        walked = np.zeros(self.p, bool)
        walked[cur] = True
        for name, (o, labels, key) in D.blocks.items():
            ix = o + np.flatnonzero(~walked[o:o + len(labels)])
            j = np.flatnonzero(blk == name) if name in RW_BLOCKS else []
            for what, r, p in (("ridge_", ix, None), ("walk_", cur[j], prev[j]) if len(j) else ("", [], None)):
                if len(r):
                    s = self.swing[r] if p is None else np.ones(len(r))
                    cov = (priors or {}).get(what + name)
                    pen = self.pen[r[0]] / s[0] if p is None else self.rw_l[j[0]]
                    self.parts.append(Part(what + name, r, p, s[:, None], np.diag(1.0 / pen) if cov is None else np.asarray(cov, float)))

    def penalty(self, W):
        g = np.zeros_like(W)
        for q in self.parts:
            q.add(g, q.s * (q.of(W) @ q.prec))
        return 0.5 * float((g * W).sum()), g

    def fg(self, theta):
        W = theta.reshape(self.p, KM)
        X, Xc = self.X, self.Xc
        _xw(X.indptr, X.indices, X.data, W, self.eta)
        if self.lift is not None:
            self.eta += self.lift
        loss = _softmax_grad(self.eta, self.y, self.w, REF, self.G, self.Hb, False)
        _xtg(Xc.indptr, Xc.indices, Xc.data, self.G, self.gW)
        pl, pg = self.penalty(W)
        self.nit += 1
        return loss + pl, (self.gW + pg).ravel()

    def probs(self, W):
        e = predict_eta(self.X, W)
        if self.lift is not None:
            e += self.lift
        a = np.maximum(e.max(1), 0.0)[:, None]
        q = np.exp(e - a)
        return q / (q.sum(1, keepdims=True) + np.exp(-a))

    def row_curves(self, W, prior=True):
        """Each coefficient row's own 10 x 10 piece of the curvature at W: the data's, and the priors' unless told not to."""
        Xc = self.Xc
        H = np.zeros((self.p, KM, KM))
        _column_curve(Xc.indptr, Xc.indices, Xc.data, self.probs(W), self.w, H)
        for q in self.parts if prior else ():
            H[q.ix] += q.s[:, :, None] * q.prec
            if q.prev is not None:
                H[q.from_] += q.s[q.on][:, :, None] * q.prec
        return H

    def hessian_diag(self):
        return np.einsum("jaa->ja", self.row_curves(self.W)).copy()

    def solve(self, W0=None, maxiter=400, tol=1e-7, maxcor=20):
        """L-BFGS in coordinates where every row's own curvature at the start is the identity. Sets self.W, returns scipy's result."""
        W0 = np.zeros((self.p, KM)) if W0 is None else np.asarray(W0, float)
        C = np.linalg.cholesky(np.linalg.inv(self.row_curves(W0)))
        z0 = np.linalg.solve(C, W0[:, :, None]).ravel()

        def fg(z):
            loss, g = self.fg(np.einsum("jab,jb->ja", C, z.reshape(self.p, KM)).ravel())
            return loss, np.einsum("jba,jb->ja", C, g.reshape(self.p, KM)).ravel()
        res = minimize(fg, z0, jac=True, method="L-BFGS-B", options=dict(maxiter=maxiter, maxcor=maxcor, ftol=tol, gtol=1e-6))
        self.W = np.einsum("jab,jb->ja", C, res.x.reshape(self.p, KM))
        return res

    def fit(self, W0=None, maxiter=400, tol=1e-7, **_):
        """The interface of the ridge fitter: solve, then the rates a simulation needs that draws the swings (`given`), and the match
        situation again for a forecast that knows no swing."""
        self.res = self.solve(W0, maxiter if W0 is not None else max(maxiter, 800), tol)
        self.mode = self.W
        self.given = self.settle(self.W)
        self.W = self.marginal(self.mode)
        return self.W

    def settle(self, W, rounds=4, maxiter=60, tol=1e-9):
        """W for a simulation that draws the swings. `solve` puts every row at its most likely value given the others. Swings are vague and
        rates are not linear in them: a rate averaged over what a swing may have been is above the rate at its most likely value, so the
        rest of the fit comes out too high to make up for it, by about half the swing's variance (made-up matches: wickets 9%, sixes 18%,
        no-balls 32%). What is wanted are the rows at which the averaged rates fit the deliveries. An averaged rate is close to the rate
        at log-odds lifted by `_lift`, with each row's own curvature for what is known of it; the lift leans on the rates, so it is found
        again `rounds` times. It stays in self.lifted: with it the rows returned give the averaged rates."""
        X, self.settle_steps = self.X, []
        swing = np.where(np.isin(np.arange(self.p), self.rows(RANDOM)), self.swing, 1.0)[:, None, None]     # an old match's swing: see Part.s
        for _ in range(rounds):
            lift = np.empty((self.n, KM))
            _lift(self.probs(W), X.indptr, X.indices, X.data, swing * np.linalg.inv(self.row_curves(W)), lift)
            self.lift = lift
            self.settle_steps.append(self.solve(W, maxiter, tol).nit)
            W = self.W
        self.lifted, self.lift = self.lift, None
        return W

    @property
    def sizes(self):
        """{part: covariance}."""
        return {q.name: q.cov for q in self.parts}

    def doubt(self, f):
        """What the fit does not know, for the simulator to draw; f: its deliveries."""
        return doubt(self, f) if self.known is None else self.known

    def rows(self, names):
        return np.concatenate([np.arange(o, o + len(l)) for b, (o, l, _) in self.D.blocks.items() if b in names] or [np.zeros(0, int)])

    def marginal(self, W, maxiter=150, tol=1e-8):
        """W for a forecast that knows no swing. With swings in the fit, the situation blocks hold what the state of a match does to a ball
        of a given day. But the state also tells what kind of day it is: a man still in after 60 balls is likely having a good one, so
        the average such man is out less often than his own rates at the start of the innings say. So the situation blocks are fitted
        again, with everything else as it is and the swings left out. The swings stay in the rows returned."""
        out, V, free = W.copy(), W.copy(), self.rows(SITUATION)
        if not any(b in self.D.blocks for b in RANDOM):
            return out
        V[self.rows(RANDOM)] = 0.0
        z0 = V[free].copy()
        V[free] = 0.0
        X, off = self.X[:, free].tocsr(), predict_eta(self.X, V)
        Xc, eta, g = X.tocsc(), np.zeros((self.n, KM)), np.zeros((len(free), KM))
        parts = [q for q in self.parts if np.isin(q.ix, free).all()]
        assert sum(len(q.ix) for q in parts) == len(free) and all(q.prev is None for q in parts)
        C = np.linalg.cholesky(np.linalg.inv(self.row_curves(W)[free]))

        def fg(z):
            V[free] = np.einsum("jab,jb->ja", C, z.reshape(len(free), KM))
            _xw(X.indptr, X.indices, X.data, V[free], eta)
            np.add(eta, off, out=eta)
            loss = _softmax_grad(eta, self.y, self.w, REF, self.G, self.Hb, False)
            _xtg(Xc.indptr, Xc.indices, Xc.data, self.G, g)
            G = np.zeros_like(V)
            for q in parts:
                q.add(G, q.s * (q.of(V) @ q.prec))
            return loss + 0.5 * float((G[free] * V[free]).sum()), np.einsum("jba,jb->ja", C, g + G[free]).ravel()
        r = minimize(fg, np.linalg.solve(C, z0[:, :, None]).ravel(), jac=True, method="L-BFGS-B", options=dict(maxiter=maxiter, maxcor=20, ftol=tol, gtol=1e-6))
        out[free] = np.einsum("jab,jb->ja", C, r.x.reshape(len(free), KM))
        self.marginal_steps = r.nit
        return out


class Curvature:
    """Products with, and solves against, the whole penalised curvature at a fit."""

    def __init__(self, fitr, W):
        self.f, self.P, self.out = fitr, fitr.probs(W), np.zeros((fitr.n, KM))
        self.inv = np.linalg.inv(fitr.row_curves(W))
        self.part = np.empty(fitr.p, np.int64)
        for i, q in enumerate(fitr.parts):
            self.part[q.ix] = i

    def times(self, V):
        f, g = self.f, np.zeros((self.f.p, KM))
        _xw(f.X.indptr, f.X.indices, f.X.data, V, self.out)
        _curve(self.P, f.w, self.out)
        _xtg(f.Xc.indptr, f.Xc.indices, f.Xc.data, self.out, g)
        return g + f.penalty(V)[1]

    def solve(self, B, x=None, tol=0.02, most=150, need=None):
        """Conjugate gradients from x (or zero), until the residual of every part is `tol` of the size of its own right-hand side, outcome
        by outcome. Over all rows together, tens of thousands of swings would hide that a block of thirty is still far off, and over all
        outcomes one with hardly any spread is hidden by the others. need: the parts that have to be right (a mask), all of them if None.
        Returns (solution, steps)."""
        near, d = lambda r: np.einsum("jab,jb->ja", self.inv, r), np.einsum("jaa->ja", self.inv)
        size = lambda r: np.stack([np.bincount(self.part, r[:, a] ** 2 * d[:, a], minlength=len(self.f.parts)) for a in range(KM)], 1)
        x, r = (np.zeros_like(B), B.copy()) if x is None else (x.copy(), B - self.times(x))
        stop, z, it = tol ** 2 * size(B), near(r), 0
        if need is not None:
            stop[~need] = np.inf
        p, rz = z.copy(), float((r * z).sum())
        while it < most and (size(r) > stop).any():
            Ap = self.times(p)
            a = rz / float((p * Ap).sum())
            x += a * p
            r -= a * Ap
            z = near(r)
            old, rz, it = rz, float((r * z).sum()), it + 1
            p = z + (rz / old) * p
        return x, it


# %% what the fit does not know
def errors(fitr, W, draws, seed=0, tol=0.05, most=250):
    """Draws of the coefficients' errors: normal, with the inverse of the penalised curvature at W for covariance. Each solves the
    curvature against noise that has the curvature for covariance: every delivery's outcome drawn again, and every prior's rows. The
    solution has to be right in every part but the swings' (thousands of rows, each nearly alone, which are right long before)."""
    C, rng = Curvature(fitr, W), np.random.default_rng(seed)
    cum, at, root_w = C.P.cumsum(1), np.arange(fitr.n), np.sqrt(fitr.w)[:, None]
    L = [np.linalg.cholesky(q.prec).T for q in fitr.parts]
    for _ in range(draws):
        G, z = -C.P, np.zeros((fitr.p, KM))
        u = rng.random((fitr.n, 1))
        k, dot = (cum > u).argmax(1), cum[:, -1] <= u[:, 0]
        G[at[~dot], k[~dot]] += 1.0
        G *= root_w
        _xtg(fitr.Xc.indptr, fitr.Xc.indices, fitr.Xc.data, G, z)
        for q, l in zip(fitr.parts, L):
            q.add(z, np.sqrt(q.s) * (rng.standard_normal((len(q.ix), KM)) @ l))
        yield C.solve(z, tol=tol, most=most, need=np.array([q.name[6:] not in RANDOM for q in fitr.parts]))[0]


def doubt(fitr, f, draws=24, years=2.0, seed=0):
    """What the fit does not know, split as the simulator draws a day: {match, side, bat, bowl: covariance across the outcomes}. f: the
    deliveries of the fit. Its errors on those of the last `years` are averaged over a match, a side's batting in it, a man's own
    deliveries against his side's, and a bowler's against theirs. A match still to come is also a season on: one more step of the host's
    walk and of the calendar's."""
    W, fitr.lift = getattr(fitr, "given", fitr.W), getattr(fitr, "lifted", None)      # what is known rests on the averaged rates
    late = np.flatnonzero((f["date"] > f["date"].max() - pd.Timedelta(days=round(365.25 * years))).to_numpy())
    g = f.iloc[late]
    X, code = fitr.X[late], lambda *c: pd.factorize(pd.Series(list(zip(*[g[x].astype(str) for x in c])), dtype=object))[0]
    side, inn, bat, bowl = code("match_id", "bat_team"), code("match_id", "inn"), code("match_id", "inn", "batter"), code("match_id", "inn", "bowler")
    mean = lambda e, c: np.stack([np.bincount(c, e[:, j]) for j in range(KM)], 1) / np.bincount(c)[:, None]
    first = lambda c: np.unique(c, return_index=True)[1]
    of_side, match = first(side), pd.factorize(g["match_id"].astype(str))[0]
    pairs = [k for _, k in pd.Series(np.arange(len(of_side))).groupby(match[of_side]) if len(k) == 2]
    a, b = (np.array([k.iloc[i] for k in pairs]) for i in (0, 1))
    swings, out = fitr.rows(RANDOM), {k: np.zeros((KM, KM)) for k in ("match", "side", "bat", "bowl")}
    for E in errors(fitr, W, draws, seed):
        E[swings] = 0.0
        e = predict_eta(X, E)
        s, t = mean(e, side), mean(e, inn)
        m = s[a].T @ s[b] / len(a)
        out["match"] += 0.5 * (m + m.T)
        out["side"] += s.T @ s / len(s) - 0.5 * (m + m.T)
        for k, c in (("bat", bat), ("bowl", bowl)):
            d = mean(e, c) - t[inn[first(c)]]
            n = np.bincount(c).astype(float)
            out[k] += (d * n[:, None]).T @ d / n.sum()
    fitr.lift = None
    out = {k: v / draws for k, v in out.items()}
    for q in fitr.parts:
        if q.name in ("walk_cs", "walk_gs"):
            out["match"] += q.cov
    return out


# %% sizing one part, given everything else
def root(A, power=0.5):
    v, U = np.linalg.eigh(0.5 * (A + A.T))
    return (U * np.maximum(v, 1e-14) ** power) @ U.T


def informed(part, H, gain):
    """What the data say of each row of a part: its information (rows, 10, 10) in units where the prior is the part's covariance.

    H, the data's own curvature of every row, is the information there would be if every other row were known. It is scaled outcome by
    outcome until the prior gives way to it, on average over the rows, as far as `gain` says it does with nothing known. `gain` holds that
    share and its standard error. Where the probes leave it vague the scale stays near one: other rows seldom take away more than half."""
    I = H[part.ix]
    if part.prev is not None:   # a step is known through the rows on both sides of it
        E = 1e-9 * np.eye(KM)
        I = I.copy()
        I[part.on] = np.linalg.inv(np.linalg.inv(I[part.on] + E) + np.linalg.inv(H[part.from_] + E))
    I = I / part.s[:, :, None]
    s, var = part.s[:, 0] / part.s.sum(), np.diag(part.cov)
    alone = np.clip(1 - np.einsum("j,jaa->a", s, np.linalg.inv(part.prec + I)) / var, 1e-9, 1 - 1e-6)
    sure = (alone / np.maximum(gain[1], 1e-12)) ** 2 / 4       # against a belief of one, give or take a half
    want = np.clip(alone * np.clip((gain[0] / alone * sure + 1) / (sure + 1), 0.02, 3.0), 1e-9, 0.995)
    e = np.ones(KM)
    for _ in range(12):
        post = np.linalg.inv(part.prec + e[:, None] ** 0.5 * I * e ** 0.5)
        have = np.clip(1 - np.einsum("j,jaa->a", s, post) / var, 1e-9, 1 - 1e-6)
        e = np.clip(e * (want / (1 - want)) / (have / (1 - have)), 0.01, 5.0)
    return e[:, None] ** 0.5 * I * e ** 0.5


def fitted(I, B, s, C):
    """Rows with information I about them and I x = B known, drawn from a normal with covariance C: (their log-likelihood up to a
    constant, the weighted sums over the rows of what they come out as squared, and of the prior minus the posterior covariance)."""
    P = np.linalg.inv(C)
    V = np.linalg.inv(I + P)
    U = np.einsum("jab,jb->ja", V, B)
    ll = 0.5 * float(s @ ((U * B).sum(1) - np.linalg.slogdet(I + P)[1] - np.linalg.slogdet(C)[1]))
    return ll, (s[:, None] * U).T @ U, s.sum() * C - np.einsum("j,jab->ab", s, V), V


def spreads(d, b, s):
    """Each outcome's variance by itself: the most likely one, for rows with information d and d x = b known, and with a belief that an
    outcome varies about as much as others of its kind (runs, dismissals, extras). The belief is a t distribution of the log ratio to their
    common size, which the data choose too: a factor two in the spread is nothing much, and a factor ten costs little more than five.
    Found on a grid, so neither a flat likelihood nor the size a block starts from can hold it back."""
    lv = np.linspace(2 * np.log(SMALL), 2 * np.log(LARGE), 171)
    ll = np.stack([0.5 * (s[:, None] * (b * b / (d + np.exp(-u)) - np.log1p(d * np.exp(u)))).sum(0) for u in lv])      # (sizes, outcomes)
    like, out = -2.0 * np.log1p(((lv[:, None] - lv) / 1.4) ** 2 / 3), np.zeros(KM)                                      # 3 degrees of freedom
    for g in GROUPS:
        both = ll[:, g, None] + like[:, None, :]                                                                        # (sizes, outcomes, centres)
        out[g] = np.exp(lv[both[:, :, both.max(0).sum(0).argmax()].argmax(0)])
    return out


def resize(part, W, H, gain, own=OWN, steps=40):
    """A part's next covariance: the most likely one given what the data say of each row, by Fisher scoring with step halving.

    A block of a few rows cannot say how ten outcomes move together, or even how far each one does. So the outcomes are first sized apart
    (`spreads`), and the matrix is then drawn to those variances with `own` rows' worth of belief. What the data say of a row leans on the
    present size of the other blocks, so no spread changes by more than a factor two a round."""
    I, s, U0 = informed(part, H, gain), part.s[:, 0], part.of(W)
    B = np.einsum("jab,jb->ja", I + part.prec, U0)
    d = np.maximum(np.einsum("jaa->ja", I), 1e-12)
    apart = np.diag(spreads(d, U0 * (d + 1 / np.diag(part.cov)), s))
    C = apart

    def score(C):
        ll, S, R, V = fitted(I, B, s, C)
        P = np.linalg.inv(C)
        return ll - 0.5 * own * (np.linalg.slogdet(C)[1] + np.trace(apart @ P)), S, R, V, P
    now = score(C)
    for _ in range(steps):
        ll, S, R, V, P = now
        L, Li = root(C), root(C, -0.5)
        K = np.eye(KM) - Li @ V @ Li                          # how far each row is pinned down, as a share of the prior
        G = ((s[:, None] * K.reshape(len(s), -1)).T @ K.reshape(len(s), -1)).reshape(KM, KM, KM, KM)
        A = G.transpose(0, 3, 1, 2).reshape(KM * KM, KM * KM) + own * np.eye(KM * KM)          # D[b, c] -> sum of (K D K)[a, d]
        D = np.linalg.solve(A, (Li @ (S - R + own * (apart - C)) @ Li).ravel()).reshape(KM, KM)
        v, U = np.linalg.eigh(0.5 * (D + D.T))
        t, best = 1.0, None
        while t > 0.01:                                       # a full step if it helps, else half of it, and so on
            C2 = L @ (U * np.exp(t * np.clip(np.log(np.maximum(1 + v, 0.1)), -1.5, 1.5))) @ U.T @ L
            w2, U2 = np.linalg.eigh(0.5 * (C2 + C2.T))
            C2 = (U2 * np.clip(w2, SMALL ** 2, LARGE ** 2)) @ U2.T
            best = score(C2)
            if best[0] > ll:
                break
            t, best = t / 2, None
        if best is None:
            break
        small = np.abs(np.log(np.diag(C2) / np.diag(C))).max() < 2e-3
        C, now = C2, best
        if small:
            break
    L, Li = root(part.cov), root(part.cov, -0.5)
    v, U = np.linalg.eigh(Li @ C @ Li)
    return L @ (U * np.clip(v, 0.25, 4.0)) @ U.T @ L


def damped(old, new, was=None):
    """Blocks that share a signal are all resized at once, so together they can go too far, and come back the next round, and so on for ever.
    So an outcome's spread goes half as far as before whenever it turns round, and a fifth further than before while it does not.
    Returns (covariance, (share of the way, move) for the next round)."""
    move = 0.5 * np.log(np.diag(new) / np.diag(old))
    share, before = was if was is not None else (np.ones(KM), np.zeros(KM))
    share = np.where(move * before < 0, share / 2, np.minimum(1.2 * share, 1.0))
    z = np.exp((share - 1.0) * move)
    return new * np.outer(z, z), (share, move)


def gains(fitr, W, probes, seed, last, need=None):
    """For every part, the share of each outcome's prior variance that the data take away, averaged over its rows, and its standard error,
    from random probes of the inverse curvature. Taking prior minus posterior inside each probe removes most of its noise: where the data
    say little the two are nearly equal. The probes are the same in every round, so their noise does not jog the sizes, and each solve
    starts from the last round's answer, kept in `last`. need: the parts whose share is wanted."""
    C, out, its, rng = Curvature(fitr, W), [[] for _ in fitr.parts], 0, np.random.default_rng(seed)
    for i in range(probes):
        z, eps = np.zeros((fitr.p, KM)), []
        for q in fitr.parts:
            e = rng.choice((-1.0, 1.0), (len(q.ix), KM))
            eps.append(e)
            q.add(z, e * np.sqrt(q.s))
        x, k = C.solve(z, last.get(i), tol=0.05, most=250, need=need)
        last[i], its = x, its + k
        for q, e, o in zip(fitr.parts, eps, out):
            o.append((e @ q.cov - np.sqrt(q.s) * q.of(x)) * e / np.diag(q.cov))
    res = []
    for q, o in zip(fitr.parts, out):
        w, o = q.s[:, 0] / q.s.sum(), np.stack(o)               # (probes, rows, outcomes)
        m = np.einsum("j,ijk->k", w, o) / probes
        res.append((m, np.sqrt(np.einsum("j,ijk->k", w ** 2, (o - m) ** 2)) / probes))
    return res, its // probes


# %% the loop
def table(fitr, new, R, fit, moves):
    """One line per part: rows, coefficients the data pin down, how far the spreads they pin down want to move, every outcome's spread, two
    correlations, and `fit_`: the fitted rows' mean square over what the old size makes of it (above one: too small)."""
    rows, at = [], NAMES.index
    for q, c, r, f, m in zip(fitr.parts, new, R, fit, moves):
        b, known = np.sqrt(np.diag(c)), np.maximum(r[0] - r[1], 1e-9)
        rows.append(dict(part=q.name, rows=len(q.ix), pinned=float(r[0].sum()) * len(q.ix), moved=float(known @ np.abs(m) / known.sum()),
                         **{n: b[k] for k, n in enumerate(NAMES)},
                         r14=c[at("r1"), at("r4")] / (b[at("r1")] * b[at("r4")]), r46=c[at("r4"), at("r6")] / (b[at("r4")] * b[at("r6")]),
                         **{"fit_" + n: f[at(n)] for n in ("wide", "wicket", "r1", "r4", "r6")}))
    return pd.DataFrame(rows)


def size(X, y, w, D, lam, W=None, priors=None, rounds=8, probes=4, seed=0, say=print, keep=None, hold=(), still=0.02):
    """Covariances for every part of a design but the overall level, the parts of a few rows and those named in `hold`, which stay as they
    are. Goes on until the spreads want to move by less than `still`, averaged over what the data pin down, and none is still growing, or for
    `rounds` rounds. Returns ({part: covariance}, the last fit's coefficients, the last round's table). `priors`: sizes to go on from."""
    last, was = {}, {}
    for r in range(rounds):
        t = time.time()
        f = PriorFitter(X, y, w, D, lam, priors)
        res = f.solve(W)
        W, tf = f.W, time.time() - t
        need = np.array([len(q.ix) >= FEW and q.name not in hold for q in f.parts])
        R, its = gains(f, W, probes, seed, last, need)
        H = f.row_curves(W, prior=False)
        new, fit, moves = [], [], []
        for q, g, n in zip(f.parts, R, need):
            if n:
                c, was[q.name] = damped(q.cov, resize(q, W, H, g), was.get(q.name))
                u, m = (q.s * q.of(W) ** 2).sum(0) / q.s.sum() / np.diag(q.cov) / np.maximum(g[0], 1e-9), was[q.name][1]
            else:
                c, u, m = q.cov, np.full(KM, np.nan), np.zeros(KM)
            new.append(c)
            fit.append(u)
            moves.append(m)
        T = table(f, new, R, fit, moves)
        priors = {q.name: np.round(c, 8).tolist() for q, c in zip(f.parts, new)}
        m = T[need & (T["pinned"] > 0.5 * KM)]
        mean = float(m["moved"] @ m["pinned"] / m["pinned"].sum()) if len(m) else 0.0
        if len(m):
            say(f"round {r + 1}: fit {res.nit} steps {tf:.0f}s, probes of {its} steps, {time.time() - t:.0f}s in all; loss {res.fun:.0f}; "
                f"spreads want to move by {100 * mean:.1f}% on average, {100 * m['moved'].max():.0f}% at most ({m.loc[m['moved'].idxmax(), 'part']})")
        if keep:
            keep(priors, T, r)
        grows = max((float((m * (np.diag(c) > 1e-4)).max()) for m, c in zip(moves, new)), default=0.0)     # a spread that starts far too small
        if mean < still and grows < 0.2:                                                                   # pins nothing down at first
            break
    return priors, W, T


def load(name):
    """static/priors_<name>.json: {"cov": {part: covariance}, "doubt": {what: covariance}, and where they come from}."""
    d = json.loads((STATIC / f"priors_{name}.json").read_text())
    assert d["outcomes"] == NAMES, "sized for other outcomes"
    return d


def load_sizes(name):
    """{part: covariance} of static/priors_<name>.json."""
    return load(name)["cov"]


def load_doubt(name):
    """What a fit with those sizes does not know: {match, side, bat, bowl: covariance}, or None if the file does not say."""
    d = load(name).get("doubt")
    return {k: np.array(c) for k, c in d.items()} if d else None


def write_static(priors, name, doubt=None, **info):
    """Sizes as the build reads them: static/priors_<name>.json, tracked, one line per part."""
    show = lambda C: ",\n".join(f' "{k}": {json.dumps([[float(f"{x:.4g}") for x in r] for r in np.asarray(c).tolist()])}' for k, c in C.items())
    head = "".join(f' "{k}": {json.dumps(v)},\n' for k, v in {**info, "outcomes": NAMES}.items())
    more = f',\n "doubt": {{\n{show(doubt)}}}' if doubt else ""
    p = STATIC / f"priors_{name}.json"
    p.write_text("{\n" + head + ' "cov": {\n' + show(priors) + "}" + more + "\n}\n")
    return p


def publish(key, name, fold):
    """Copy a run's sizes to static/priors_<key>.json, with what a fit that has them does not know."""
    from models.intl.backtest import folds
    p = folds.BASE / f"priors_{key}_{name}_{fold}.json"
    rounds = int(pd.read_csv(p.with_suffix(".csv"))["round"].max())
    return write_static(json.loads(p.read_text()), key, json.loads((p.parent / f"doubt_{key}_{name}_{fold}.json").read_text()),
                        sized_on=f"deliveries before {folds.cut_of(fold).date()}", variant=name, rounds=rounds)


def write_doubt(key, name, fold):
    """Work out what a fit with a run's sizes does not know, for the simulator to draw, and write it beside them."""
    from models.intl.backtest import folds, lab
    from models.intl.backtest.warm import warm_start
    from models.intl.config import FORMATS
    from models.intl.fit import build_design
    f, w, idx, hl, lam, _, _ = lab.training(key, name, fold)
    at = folds.BASE / f"priors_{key}_{name}_{fold}.json"
    d = pickle.loads(at.with_suffix(".pkl").read_bytes())
    D, X = build_design(f, idx, FORMATS[key], lam)
    fitr = PriorFitter(X, f["y"].to_numpy(), w, D, lam, json.loads(at.read_text()))
    fitr.fit(warm_start(d["W"], d["blocks"], D.blocks, D.p)[0])
    out = doubt(fitr, f)
    (at.parent / f"doubt_{key}_{name}_{fold}.json").write_text(json.dumps({k: np.round(c, 8).tolist() for k, c in out.items()}))
    return out


def run(key, name, fold, rounds=8, probes=4, start=None, hold=False):
    """Size a lab variant on a fold's training deliveries. `start`: the sizes of an earlier run (its .json; the .pkl beside it is where the
    first fit starts). hold: leave the swings' sizes as they are there."""
    from models.intl.backtest import folds, lab
    from models.intl.backtest.warm import warm_start
    from models.intl.config import FORMATS
    from models.intl.fit import build_design
    f, w, idx, hl, lam, W, blocks = lab.training(key, name, fold)
    if start:
        near = Path(start).with_suffix(".pkl")
        start = json.loads(Path(start).read_text())
        if near.exists():
            W, blocks = (pickle.loads(near.read_bytes())[k] for k in ("W", "blocks"))
    D, X = build_design(f, idx, FORMATS[key], lam)
    W0 = None if W is None else warm_start(W, blocks, D.blocks, D.p)[0]
    out = folds.BASE / f"priors_{key}_{name}_{fold}.json"

    hist = []

    def keep(priors, T, r):
        for p in (out, out.with_suffix(f".r{r + 1}.json")):
            p.write_text(json.dumps(priors))
        hist.append(T.assign(round=r + 1))
        pd.concat(hist).to_csv(out.with_suffix(".csv"), index=False)
    print(f"{key} {name}/{fold}: {len(f):,} deliveries, {D.p:,} rows", flush=True)
    pri, W, T = size(X, f["y"].to_numpy(), w, D, lam, W0, start, rounds, probes, say=lambda s: print(f"{key} {name}/{fold} {s}", flush=True), keep=keep,
                     hold=["ridge_" + b for b in RANDOM] if hold else ())
    out.with_suffix(".pkl").write_bytes(pickle.dumps(dict(W=W, blocks=D.blocks)))     # where the next fit can start
    return pri, W, T


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("key"), a.add_argument("variant"), a.add_argument("fold")
    a.add_argument("--rounds", type=int, default=8), a.add_argument("--probes", type=int, default=4), a.add_argument("--start")
    a.add_argument("--hold", action="store_true"), a.add_argument("--publish", action="store_true"), a.add_argument("--doubt", action="store_true")
    a = a.parse_args()
    if a.publish:
        print("wrote", publish(a.key, a.variant, a.fold))
    elif a.doubt:
        print(pd.DataFrame({k: np.sqrt(np.diag(c)) for k, c in write_doubt(a.key, a.variant, a.fold).items()}, NAMES).T.round(3).to_string())
    else:
        print(run(a.key, a.variant, a.fold, a.rounds, a.probes, a.start, a.hold)[2].round(3).to_string(index=False))
