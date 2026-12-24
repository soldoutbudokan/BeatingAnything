"""Priors of the ball model, sized from the training deliveries alone.

    python -m models.intl.priors test size3crease y2015 [--rounds 8] [--probes 4] [--start FILE] [--hold]
    python -m models.intl.priors test size3crease h2019a --doubt          (what else goes with that run's sizes: see `write_doubt`)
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
from 2015 to 2018 it stayed the same within a few hundredths. It takes long to work out, so it is done once and kept beside the sizes, as is
the share of the swings' lift that holds (see PriorFitter.settle).

Files: data/processed/intl/backtest/priors_<format>_<variant>_<fold>.json, {part: covariance} (every round's beside it, .r1.json and so on),
a .csv with every round's table, and doubt_<format>_<variant>_<fold>.json.
"""
# %% imports
import argparse
import copy
import json
import pickle
import time
from pathlib import Path

import numba as nb
import numpy as np
import pandas as pd
from scipy.linalg import cho_factor, cho_solve, solve_triangular
from scipy.optimize import minimize

from models.intl.config import CLASSES, STATIC
from models.intl.fit import DISMISSED, EXTRAS, RANDOM, RW_BLOCKS, RWFitter, predict_eta, rw_walk
from models.ipl.fit import FREE, REF, _softmax_grad, _xw

# what a ball's rates owe to the state of the match and to the kind of men facing each other, not to who or where they are
SITUATION = ("level", "io", "ipw", "cell", "bf", "wk", "rbf", "chase", "chase_w", "chase_hi", "ev", "spin_ov", "rules", "since", "pair", "farm", "had", "mark", "fresh", "stumps", "mo",
             "mo_spin", "lead3", "setup", "pos12", "need4", "rr4", "spell", "tail", "sub", "sub_lhb", "sub_ph", "bat_role", "bowl_role")
KM = len(FREE)
NAMES = [CLASSES[k] for k in FREE]
GROUPS = [[k for k in range(KM) if k not in DISMISSED and k not in EXTRAS], DISMISSED, EXTRAS]   # runs, dismissals, extras
OWN = 8.0               # rows' worth of belief that a block's outcomes move apart from one another, and as far as others of their kind
FEW = 5                 # a part of fewer rows keeps the size it is given
SMALL, LARGE = 1e-3, 5.0   # bounds of a standard deviation, in log-odds
SHARED, OFTEN = 2500, 1e-3   # rows that are solved together: at most so many, each in at least this share of the deliveries (Scales)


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
def _own_curve(indptr, indices, data, P, w, copies):
    """copies[0, j] <- the k x k curvature of one row of coefficients, sum over its deliveries of w x^2 (diag(p) - p p'), for a design by
    deliveries; every thread adds up a stretch of them in its own copy."""
    n, (parts, p, k, _) = indptr.shape[0] - 1, copies.shape
    for t in nb.prange(parts):
        o, C = copies[t], np.empty((k, k))
        o[:] = 0.0
        for i in range(n * t // parts, n * (t + 1) // parts):
            for a in range(k):
                for b in range(k):
                    C[a, b] = -w[i] * P[i, a] * P[i, b]
                C[a, a] += w[i] * P[i, a]
            for jj in range(indptr[i], indptr[i + 1]):
                j, v = indices[jj], data[jj] * data[jj]
                for a in range(k):
                    for b in range(k):
                        o[j, a, b] += v * C[a, b]
    if parts > 1:
        for j in nb.prange(p):
            for t in range(1, parts):
                copies[0, j] += copies[t, j]


@nb.njit(parallel=True, fastmath=True)
def _overlap(indptr, indices, data, w, at, copies, most):
    """copies[0] <- the sum over the deliveries of w x x', over the rows with at >= 0 only. most: how many of them a delivery can have."""
    n, parts = indptr.shape[0] - 1, copies.shape[0]
    for t in nb.prange(parts):
        o, ix, v = copies[t], np.empty(most, np.int64), np.empty(most)
        o[:] = 0.0
        for i in range(n * t // parts, n * (t + 1) // parts):
            k = 0
            for jj in range(indptr[i], indptr[i + 1]):
                a = at[indices[jj]]
                if a >= 0:
                    ix[k], v[k] = a, data[jj]
                    k += 1
            for a in range(k):
                q = w[i] * v[a]
                for b in range(k):
                    o[ix[a], ix[b]] += q * v[b]
    for t in range(1, parts):
        copies[0] += copies[t]


@nb.njit(parallel=True, fastmath=True)
def _lift(P, indptr, indices, data, V, part, out):
    """out[i] <- what averaging over its rows, normal with covariance V[row] each, adds to delivery i's log-odds of every outcome:
    half of the sum over the rows of x^2 (V[k, k] - 2 sum_a V[k, a] p_a), the mean of a lognormal but for what all outcomes share.
    part (rows, outcomes): how much of a row's own count."""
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
                out[i, a] += v * part[r, a] * (V[r, a, a] - 2.0 * s)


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

    known: what a fit with these sizes does not know, and share: how much of what `settle` adds for the swings holds (swings.share). Both take
    long to work out, hang on the sizes and hardly on the fold, so they are worked out once and handed on with the sizes (`told`)."""

    known = share = None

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
        X = self.X
        _xw(X.indptr, X.indices, X.data, W, self.eta)
        if self.lift is not None:
            self.eta += self.lift
        loss = _softmax_grad(self.eta, self.y, self.w, REF, self.G, self.Hb, False)
        pl, pg = self.penalty(W)
        self.nit += 1
        return loss + pl, (self.pull(self.G) + pg).ravel()

    def probs(self, W):
        e = predict_eta(self.X, W)
        if self.lift is not None:
            e += self.lift
        a = np.maximum(e.max(1), 0.0)[:, None]
        q = np.exp(e - a)
        return q / (q.sum(1, keepdims=True) + np.exp(-a))

    def row_curves(self, W, prior=True):
        """Each coefficient row's own 10 x 10 piece of the curvature at W: the data's, and the priors' unless told not to."""
        X, H = self.X, np.empty((nb.get_num_threads(), self.p, KM, KM))
        _own_curve(X.indptr, X.indices, X.data, self.probs(W), self.w, H)
        H = H[0].copy() if len(H) > 1 else H[0]
        for q in self.parts if prior else ():
            H[q.ix] += q.s[:, :, None] * q.prec
            if q.prev is not None:
                H[q.from_] += q.s[q.on][:, :, None] * q.prec
        return H

    def hessian_diag(self):
        return np.einsum("jaa->ja", self.row_curves(self.W)).copy()

    def solve(self, W0=None, maxiter=400, tol=1e-7, maxcor=20):
        """L-BFGS in coordinates where the curvature at the start is near the identity (`Scales`). Sets self.W, returns scipy's result."""
        W0 = np.zeros((self.p, KM)) if W0 is None else np.asarray(W0, float)
        C = Scales(self, W0)

        def fg(z):
            loss, g = self.fg(C.out(z.reshape(self.p, KM)).ravel())
            return loss, C.pull(g.reshape(self.p, KM)).ravel()
        res = minimize(fg, C.into(W0).ravel(), jac=True, method="L-BFGS-B", options=dict(maxiter=maxiter, maxcor=maxcor, ftol=tol, gtol=1e-6))
        self.W = C.out(res.x.reshape(self.p, KM))
        return res

    def fit(self, W0=None, maxiter=400, tol=1e-7, **_):
        """The interface of the ridge fitter: solve, then the rates a simulation needs that draws the swings (`given`), and the match
        situation again for a forecast that knows no swing."""
        self.res = self.solve(W0, maxiter if W0 is not None else max(maxiter, 800), tol)
        self.mode = self.W
        self.given = self.settle(self.W)
        self.W = self.marginal(self.mode)
        return self.W

    def told(self, d):
        """Take what was worked out with the sizes: {"doubt": {what: covariance}, "share": [by outcome]}, or neither."""
        self.known = {k: np.array(c) for k, c in d["doubt"].items()} if d.get("doubt") else None
        self.share = np.array(d["share"]) if d.get("share") else None
        return self

    def settle(self, W, rounds=4, maxiter=60, tol=1e-9):
        """W for a simulation that draws the swings. `solve` puts every row at its most likely value given the others. Swings are vague and
        rates are not linear in them: a rate averaged over what a swing may have been is above the rate at its most likely value, so the
        rest of the fit comes out too high to make up for it, by about half the swing's variance (made-up matches: wickets 9%, sixes 18%,
        no-balls 32%). What is wanted are the rows at which the averaged rates fit the deliveries. An averaged rate is close to the rate
        at log-odds lifted by `_lift`, with each row's own curvature for what is known of it, and for the swings `share` of that. The lift
        leans on the rates and the rates on the lift, one down when the other goes up, so it is found again `rounds` times and goes half the
        way each time. It stays in self.lifted: with it the rows returned give the averaged rates."""
        self.settle_steps = []
        for r in range(rounds):
            new = self.lifts(W, self.lift, share=np.ones(KM) if self.share is None else self.share)
            self.lift = new if r == 0 else 0.5 * (self.lift + new)
            self.settle_steps.append(self.solve(W, maxiter, tol).nit)
            W = self.W
        self.lifted, self.lift = self.lift, None
        return W

    def lifts(self, W, lift, at=None, share=None):
        """What averaging over the rows not known for sure adds to the log-odds of every delivery (or of those numbered `at`), at the rates W and
        `lift` give. share: how much of the swings' own part counts; None: their part alone, all of it."""
        now, self.lift, swings = self.lift, lift, np.isin(np.arange(self.p), self.rows(RANDOM))
        V = np.linalg.inv(self.row_curves(W)) * np.where(swings, self.swing, 1.0)[:, None, None]     # an old match's swing: see Part.s
        part = np.where(swings[:, None], 1.0, 0.0) * np.ones(KM) if share is None else np.where(swings[:, None], share, 1.0)
        P, X = self.probs(W), self.X
        self.lift = now
        if at is not None:
            P, X = P[at], X[at]
        out = np.empty(P.shape)
        _lift(P, X.indptr, X.indices, X.data, V, part, out)
        return out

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
        if not any(b in self.D.blocks for b in RANDOM):
            return W.copy()
        free, rest, at = self.rows(SITUATION), W.copy(), np.full(self.p, -1)
        rest[np.concatenate([free, self.rows(RANDOM)])] = 0.0
        at[free] = np.arange(len(free))
        sub = copy.copy(self)                                      # the same fit with the other rows held: what they say is its lift
        sub.X, sub.p, sub.lift, sub._copies, sub.parts = self.X[:, free].tocsr(), len(free), predict_eta(self.X, rest), None, []
        for q in self.parts:
            if (at[q.ix] >= 0).any():
                assert (at[q.ix] >= 0).all() and q.prev is None
                q = copy.copy(q)
                q.ix = at[q.ix]
                sub.parts.append(q)
        assert sum(len(q.ix) for q in sub.parts) == len(free)
        self.marginal_steps = sub.solve(W[free], maxiter, tol).nit
        out = W.copy()
        out[free] = sub.W
        return out


class Scales:
    """Coordinates z, W = C z, in which the penalised curvature at a fit is near the identity: C C' is the inverse of a rough copy of it.

    The copy holds every row's own 10 x 10 piece. That leaves out that a delivery has some sixty rows, and that those many deliveries share
    (the state of the match, sides, seasons, men with long careers) can take over from one another: a solver then needs hundreds of steps to
    share out what the deliveries say between them. So for these rows the copy holds, outcome by outcome, all that lies between them: how the
    deliveries they have in common overlap, scaled to the outcome's own curvature, and their priors, walks included."""

    def __init__(self, fitr, W, most=None):
        P, most = fitr.row_curves(W), SHARED if most is None else most
        own, self.inv = np.einsum("jaa->ja", P).copy(), np.linalg.inv(P)
        X, n = fitr.X, np.bincount(fitr.X.indices, minlength=fitr.p)
        prior = np.zeros((fitr.p, KM))
        for q in fitr.parts:
            prior[q.ix] += q.s * np.diag(q.prec)
            if q.prev is not None:
                prior[q.from_] += q.s[q.on] * np.diag(q.prec)
        data = np.maximum(own - prior, 0.0)
        much = np.where(n >= max(OFTEN * fitr.n, 2), n * (data / own).mean(1), 0.0)     # deliveries, less what the prior has settled before them
        self.ix = np.sort(np.argsort(-much, kind="stable")[:most])
        self.ix = self.ix[much[self.ix] > 0]
        self.C, self.L = np.linalg.cholesky(self.inv), []
        m, at = len(self.ix), np.full(fitr.p, -1)
        if not m:
            return
        at[self.ix] = np.arange(m)
        G = np.empty((nb.get_num_threads(), m, m))      # a million deliveries summed in single precision miss by 0.2%: rows that all but add up
        _overlap(X.indptr, X.indices, X.data, fitr.w, at, G, int(np.diff(X.indptr).max()))
        G, d = G[0], np.maximum(np.diag(G[0]), 1e-12)   # to one another then no longer have a factor
        for a in range(KM):
            r = np.sqrt(data[self.ix, a] / d)
            A = G * r[:, None] * r
            for q in fitr.parts:
                i, v = at[q.ix], q.s[:, 0] * q.prec[a, a]
                on = i >= 0
                np.add.at(A, (i[on], i[on]), v[on])
                if q.prev is not None:
                    j = np.where(q.prev >= 0, at[np.maximum(q.prev, 0)], -1)
                    for to, back, one in ((j, j, 1.0), (i, j, -1.0), (j, i, -1.0)):
                        on = (to >= 0) & (back >= 0)
                        np.add.at(A, (to[on], back[on]), one * v[on])
            A[np.diag_indices(m)] *= 1 + 1e-6
            self.L.append(cho_factor(A, lower=True, overwrite_a=True, check_finite=False)[0].astype(np.float32))

    def _shared(self, U, V, how):
        """U, with the shared rows' part taken from V instead, by their own factors."""
        for a, L in enumerate(self.L):
            U[self.ix, a] = how(L, V[self.ix, a].astype(np.float32))
        return U

    def out(self, z):
        """C z."""
        return self._shared(np.einsum("jab,jb->ja", self.C, z), z, lambda L, v: solve_triangular(L, v, lower=True, trans=1, check_finite=False))

    def pull(self, g):
        """C' g."""
        return self._shared(np.einsum("jba,jb->ja", self.C, g), g, lambda L, v: solve_triangular(L, v, lower=True, check_finite=False))

    def into(self, W):
        """The z with C z = W."""
        return self._shared(np.linalg.solve(self.C, W[:, :, None])[:, :, 0], W, lambda L, v: np.tril(L).T @ v)

    def near(self, r):
        """C C' r."""
        return self._shared(np.einsum("jab,jb->ja", self.inv, r), r, lambda L, v: cho_solve((L, True), v, check_finite=False))


class Curvature:
    """Products with, and solves against, the whole penalised curvature at a fit."""

    def __init__(self, fitr, W):
        self.f, self.P, self.out, self.scales = fitr, fitr.probs(W), np.zeros((fitr.n, KM)), Scales(fitr, W)
        self.part = np.empty(fitr.p, np.int64)
        for i, q in enumerate(fitr.parts):
            self.part[q.ix] = i

    def times(self, V):
        f = self.f
        _xw(f.X.indptr, f.X.indices, f.X.data, V, self.out)
        _curve(self.P, f.w, self.out)
        return f.pull(self.out) + f.penalty(V)[1]

    def solve(self, B, x=None, tol=0.02, most=150, need=None):
        """Conjugate gradients from x (or zero), until the residual of every part is `tol` of the size of its own right-hand side, outcome
        by outcome (of the whole, if its own is nothing). Over all rows together, tens of thousands of swings would hide that a block of
        thirty is still far off, and over all outcomes one with hardly any spread is hidden by the others. need: the parts that have to be
        right (a mask), all of them if None. Returns (solution, steps)."""
        near, d = self.scales.near, np.einsum("jaa->ja", self.scales.inv)
        size = lambda r: np.stack([np.bincount(self.part, r[:, a] ** 2 * d[:, a], minlength=len(self.f.parts)) for a in range(KM)], 1)
        x, r = (np.zeros_like(B), B.copy()) if x is None else (x.copy(), B - self.times(x))
        b = size(B)
        stop, z, it = tol ** 2 * np.where(b > 0, b, b.sum()), near(r), 0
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
        z += fitr.pull(G)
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


def wanted(alone, g, se):
    """The share of the prior's variance to go by, when a block alone would give `alone` and the probes say g with standard error se. Where they
    leave it vague it stays near `alone`: other rows seldom take away more than half."""
    sure = (alone / np.maximum(se, 1e-12)) ** 2 / 4       # against a belief of one, give or take a half
    return np.clip(alone * np.clip((g / alone * sure + 1) / (sure + 1), 0.02, 3.0), 1e-9, 0.995)


def informed(part, H, gain):
    """What the data say of each row of a part: its information (rows, 10, 10) in units where the prior is the part's covariance.

    H, the data's own curvature of every row, is the information there would be if every other row were known. It is scaled outcome by
    outcome until the prior gives way to it, on average over the rows, as far as `gain` says it does with nothing known. `gain` holds that
    share and its standard error (`wanted`)."""
    I = H[part.ix] / part.s[:, :, None]
    s, var = part.s[:, 0] / part.s.sum(), np.diag(part.cov)
    alone = np.clip(1 - np.einsum("j,jaa->a", s, np.linalg.inv(part.prec + I)) / var, 1e-9, 1 - 1e-6)
    want = wanted(alone, *gain[:2])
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


LV = np.linspace(2 * np.log(SMALL), 2 * np.log(LARGE), 171)      # the log variances tried


def by_row(d, b, s):
    """Log-likelihood of every log variance in LV, outcome by outcome, for rows with information d and d x = b known."""
    return np.stack([0.5 * (s[:, None] * (b * b / (d + np.exp(-u)) - np.log1p(d * np.exp(u)))).sum(0) for u in LV])


class Chains:
    """The levels of a walk, chain by chain (a host's seasons), and exact sums over them: every level leans on the one before."""

    def __init__(self, part):
        after = {int(p): k for k, p in enumerate(part.prev)}                    # level -> the step that leaves it
        roots = [int(p) for p in part.prev if p not in set(part.ix.tolist())]
        chains = []
        for r in roots:
            c = [r]
            while c[-1] in after:
                c.append(int(part.ix[after[c[-1]]]))
            chains.append(c)
        self.T = max(map(len, chains))
        self.at = np.array([c + [-1] * (self.T - len(c)) for c in chains])       # (chains, seasons), -1 past the end
        self.on = self.at >= 0
        self.steps = len(part.ix)

    def of(self, V):
        """(chains, seasons, outcomes) from one row a coefficient; zero past the end."""
        return np.where(self.on[:, :, None], V[np.maximum(self.at, 0)], 0.0)

    def solve(self, I, b, first, var):
        """For levels with information I and I x = b known (chains, seasons, outcomes), the first of a chain with variance `first` (outcomes)
        and every step with variance `var` (..., outcomes): (log-likelihood summed over the chains, mean variance left of a first level, and
        of a step)."""
        on, var = self.on[:, :, None], np.asarray(var, float)[..., None, :]
        p, y, d, ll, back = 1.0 / var, 0.0, None, 0.0, []
        for t in range(self.T):
            A = np.where(on[:, t], I[:, t] + (1.0 / first if t == 0 else p) + (p * on[:, t + 1] if t + 1 < self.T else 0.0), 1.0)
            l = np.zeros(()) if t == 0 else np.where(on[:, t], -p / d, 0.0)      # what of the season before is left in this one
            y = b[:, t] - l * y
            d = A if t == 0 else A + l * p
            ll = ll + 0.5 * (y * y / d - np.log(d)).sum(-2)
            back.append((l, d))
        ll = ll - 0.5 * (len(on) * np.log(first) + self.steps * np.log(var[..., 0, :]))
        left, after = 0.0, None
        for t in range(self.T - 1, -1, -1):
            l, d = back[t]
            own = 1.0 / d + (0.0 if after is None else back[t + 1][0] ** 2 * after)
            if after is not None:                                               # season t + 1 minus season t
                left = left + np.where(on[:, t + 1], after + own + 2 * back[t + 1][0] * after, 0.0).sum(-2)
            after = own
        return ll, after.mean(-2), left / self.steps


def spreads(ll):
    """Each outcome's variance by itself: the most likely one by ll (sizes, outcomes), and with a belief that an outcome varies about as much
    as others of its kind (runs, dismissals, extras). The belief is a t distribution of the log ratio to their common size, which the data
    choose too: a factor two in the spread is nothing much, and a factor ten costs little more than five. Found on a grid, so neither a flat
    likelihood nor the size a block starts from can hold it back."""
    lv, out = LV, np.zeros(KM)
    like = -2.0 * np.log1p(((lv[:, None] - lv) / 1.4) ** 2 / 3)                                                         # 3 degrees of freedom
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
    apart = np.diag(spreads(by_row(d, U0 * (d + 1 / np.diag(part.cov)), s)))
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
    return at_most_double(part.cov, C)


def at_most_double(old, new):
    """`new`, but with no spread less than half or more than twice what it is under `old`, in any direction."""
    L, Li = root(old), root(old, -0.5)
    v, U = np.linalg.eigh(Li @ new @ Li)
    return L @ (U * np.clip(v, 0.25, 4.0)) @ U.T @ L


def resize_walk(part, first, W, H, gain, gain1, own=OWN):
    """A walk's next covariance; first: the part with the chains' first levels, gain1 what the probes say of it. What the data say of a step
    leans on the steps before and after it, so steps cannot be weighed one by one, as `resize` does with rows: on made-up walks that came out
    at three to seven times the truth and never settled. A chain as a whole can be weighed exactly. The data's information on every level is
    scaled, as in `informed`, until first levels and steps give way to the data as far as the probes say (while the steps are small only the
    first level tells). That sizes the outcomes. How they move together comes from the fitted steps: at the most likely covariance their
    mean square is what the data have taken away of the prior's. Beliefs as in `resize`."""
    chains, C, (g, se, R) = Chains(part), part.cov, gain
    var, tau, x = np.diag(C), np.diag(first.cov), chains.of(W)
    I = chains.of(np.einsum("jaa->ja", H))
    scales, off = np.geomspace(0.02, 5.0, 111), []
    for e in scales:
        _, one, step = chains.solve(I * e, 0 * I, tau, var)
        off.append(((1 - step / var - g) / np.maximum(se, 1e-3)) ** 2 + ((1 - one / tau - gain1[0]) / np.maximum(gain1[1], 1e-3)) ** 2 + (np.log2(e)) ** 2)
    e = scales[np.argmin(off, 0)]
    step = np.where(chains.on[:, 1:, None], np.diff(x, axis=1), 0.0) / var
    b = I * e * x
    b[:, 0] += x[:, 0] / tau
    b[:, 1:] += step
    b[:, :-1] -= step
    apart = spreads(chains.solve(I * e, b, tau, np.exp(LV)[:, None] * np.ones(KM))[0])
    U, g = part.of(W), np.clip(np.maximum(g, se), 1e-6, 1.0)      # nothing is known better than the probes say
    m = len(U) * np.sqrt(np.outer(g, g))                          # the steps are worth this many independent looks
    C2 = (m * (C + (U.T @ U / len(U) - R) / np.sqrt(np.outer(g, g))) + own * np.diag(apart)) / (m + own)
    v, Q = np.linalg.eigh(0.5 * (C2 + C2.T))
    C2 = (Q * np.maximum(v, 0.02 * v.max())) @ Q.T                # the noise of the probes can take a direction below zero
    z = np.sqrt(apart / np.diag(C2))
    return at_most_double(C, C2 * np.outer(z, z))


def damped(old, new, was=None, way=1.0):
    """Blocks that share a signal are all resized at once, so together they can go too far, and come back the next round, and so on for ever.
    So an outcome's spread goes half as far as before whenever it turns round, and a fifth further than before while it does not; `way` is how
    far the first round goes. Never further than `new` asks for: steps up to three times as long, tried to hurry the blocks that creep, did not
    come to rest on made-up walks, and the sizes they led to were the worse ones on held-out Tests. Returns (covariance, (share of the way,
    move) for the next round)."""
    move = 0.5 * np.log(np.diag(new) / np.diag(old))
    share, before = was if was is not None else (np.full(KM, way), np.zeros(KM))
    share = np.where(move * before < 0, share / 2, np.minimum(1.2 * share, 1.0))
    z = np.exp((share - 1.0) * move)
    return new * np.outer(z, z), (share, move)


def gains(fitr, W, probes, seed, last, need=None):
    """For every part, the share of each outcome's prior variance that the data take away, averaged over its rows, its standard error, and
    what they take away of the whole covariance, from random probes of the inverse curvature. Taking prior minus posterior inside each probe
    removes most of its noise: where the data say little the two are nearly equal. The probes are the same in every round, so their noise
    does not jog the sizes, and each solve starts from the last round's answer, kept in `last`: what a round leaves undone (a few small
    blocks that all but repeat one another; the men's shares stand after 50 steps) the next one goes on with. need: the parts whose share is
    wanted."""
    C, out, its, rng = Curvature(fitr, W), [[] for _ in fitr.parts], 0, np.random.default_rng(seed)
    away = [np.zeros((KM, KM)) for _ in fitr.parts]
    for i in range(probes):
        z, eps = np.zeros((fitr.p, KM)), []
        for q in fitr.parts:
            e = rng.choice((-1.0, 1.0), (len(q.ix), KM))
            eps.append(e)
            q.add(z, e * np.sqrt(q.s))
        x, k = C.solve(z, last.get(i), tol=0.05, most=120, need=need)
        last[i], its = x, its + k
        for q, e, o, A in zip(fitr.parts, eps, out, away):
            v = e @ q.cov - np.sqrt(q.s) * q.of(x)
            A += (q.s * e).T @ v / q.s.sum() / probes
            o.append(v * e / np.diag(q.cov))
    res = []
    for q, o, A in zip(fitr.parts, out, away):
        w, o = q.s[:, 0] / q.s.sum(), np.stack(o)               # (probes, rows, outcomes)
        m = np.einsum("j,ijk->k", w, o) / probes
        res.append((m, np.sqrt(np.einsum("j,ijk->k", w ** 2, (o - m) ** 2)) / probes, 0.5 * (A + A.T)))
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


def size(X, y, w, D, lam, W=None, priors=None, rounds=8, probes=4, seed=0, say=print, keep=None, hold=(), still=0.02, way=1.0):
    """Covariances for every part of a design but the overall level, the parts of a few rows and those named in `hold`, which stay as they
    are. Goes on until the spreads want to move by less than `still`, averaged over what the data pin down, and none is still growing, or for
    `rounds` rounds. Returns ({part: covariance}, the last fit's coefficients, the last round's table). `priors`: sizes to go on from; way: see
    `damped`."""
    last, was = {}, {}
    for r in range(rounds):
        t = time.time()
        f = PriorFitter(X, y, w, D, lam, priors)
        res = f.solve(W)
        W, tf = f.W, time.time() - t
        need = np.array([len(q.ix) >= FEW and q.name not in hold for q in f.parts])
        walked = {"ridge" + q.name[4:] for q, n in zip(f.parts, need) if n and q.prev is not None}      # their first levels are looked at too
        R, its = gains(f, W, probes, seed, last, need | np.array([q.name in walked for q in f.parts]))
        H = f.row_curves(W, prior=False)
        new, fit, moves, named = [], [], [], {q.name: (q, g) for q, g in zip(f.parts, R)}
        for q, g, n in zip(f.parts, R, need):
            if n:
                if q.prev is None:
                    c = resize(q, W, H, g)
                else:
                    first, g1 = named["ridge" + q.name[4:]]
                    c = resize_walk(q, first, W, H, g, g1)
                c, was[q.name] = damped(q.cov, c, was.get(q.name), way)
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
            keep(priors, T, r, W)
        grows = max((float((m * (np.diag(c) > 1e-4)).max()) for m, c in zip(moves, new)), default=0.0)     # a spread that starts far too small
        if mean < still and grows < 0.2:                                                                   # pins nothing down at first
            break
    return priors, W, T


def load(name):
    """static/priors_<name>.json: {"cov": {part: covariance}, "doubt": {what: covariance}, and where they come from}."""
    d = json.loads((STATIC / f"priors_{name}.json").read_text())
    assert d["outcomes"] == NAMES, "sized for other outcomes"
    return d


def write_static(priors, name, doubt=None, **info):
    """Sizes as the build reads them: static/priors_<name>.json, tracked, one line per part."""
    show = lambda C: ",\n".join(f' "{k}": {json.dumps([[float(f"{x:.4g}") for x in r] for r in np.asarray(c).tolist()])}' for k, c in C.items())
    head = "".join(f' "{k}": {json.dumps(v)},\n' for k, v in {**info, "outcomes": NAMES}.items())
    more = f',\n "doubt": {{\n{show(doubt)}}}' if doubt else ""
    p = STATIC / f"priors_{name}.json"
    p.write_text("{\n" + head + ' "cov": {\n' + show(priors) + "}" + more + "\n}\n")
    return p


def publish(key, name, fold):
    """Copy a run's sizes to static/priors_<key>.json, with what was worked out with them (`write_doubt`)."""
    from models.intl.backtest import folds
    p = folds.BASE / f"priors_{key}_{name}_{fold}.json"
    d = json.loads((p.parent / f"doubt_{key}_{name}_{fold}.json").read_text())
    return write_static(json.loads(p.read_text()), key, d["doubt"], share=d["share"], sized_on=f"deliveries before {folds.cut_of(fold).date()}", variant=name)


def write_doubt(key, name, fold):
    """Work out what a fit with a run's sizes does not know, for the simulator to draw, and how much of the swings' lift holds (swings.share).
    Written beside the sizes for every later fit that has them."""
    from models.intl import swings
    from models.intl.backtest import folds, lab
    from models.intl.backtest.warm import warm_start
    from models.intl.config import FORMATS
    from models.intl.fit import build_design
    f, w, idx, hl, lam, _, _ = lab.training(key, name, fold)
    at = folds.BASE / f"priors_{key}_{name}_{fold}.json"
    d = pickle.loads(at.with_suffix(".pkl").read_bytes())
    D, X = build_design(f, idx, FORMATS[key], lam)
    fitr = PriorFitter(X, f["y"].to_numpy(), w, D, lam, json.loads(at.read_text()))
    fitr.solve(warm_start(d["W"], d["blocks"], D.blocks, D.p)[0])
    fitr.given = fitr.settle(fitr.W)
    fitr.share = swings.share(fitr, f)
    fitr.given = fitr.settle(fitr.given)
    out = {"doubt": {k: np.round(c, 8).tolist() for k, c in doubt(fitr, f).items()}, "share": np.round(fitr.share, 4).tolist()}
    (at.parent / f"doubt_{key}_{name}_{fold}.json").write_text(json.dumps(out))
    return out


def run(key, name, fold, rounds=8, probes=4, start=None, hold=False, way=None):
    """Size a lab variant on a fold's training deliveries. `start`: the sizes of an earlier run (its .json; the .pkl beside it is where the
    first fit starts); near the end the sizes of rare outcomes swing about it, so the first round then goes half of the way unless `way` says
    otherwise. hold: leave the swings' sizes as they are there."""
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

    def keep(priors, T, r, W):       # every round, so that a run that is stopped loses one round at most
        for p in (out, out.with_suffix(f".r{r + 1}.json")):
            p.write_text(json.dumps(priors))
        out.with_suffix(".pkl").write_bytes(pickle.dumps(dict(W=W, blocks=D.blocks)))     # where the next fit can start
        hist.append(T.assign(round=r + 1))
        pd.concat(hist).to_csv(out.with_suffix(".csv"), index=False)
    print(f"{key} {name}/{fold}: {len(f):,} deliveries, {D.p:,} rows", flush=True)
    pri, W, T = size(X, f["y"].to_numpy(), w, D, lam, W0, start, rounds, probes, say=lambda s: print(f"{key} {name}/{fold} {s}", flush=True), keep=keep,
                     hold=["ridge_" + b for b in RANDOM] if hold else (), way=way or (0.5 if start else 1.0))
    return pri, W, T


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("key"), a.add_argument("variant"), a.add_argument("fold")
    a.add_argument("--rounds", type=int, default=8), a.add_argument("--probes", type=int, default=4), a.add_argument("--start")
    a.add_argument("--way", type=float), a.add_argument("--hold", action="store_true"), a.add_argument("--publish", action="store_true"), a.add_argument("--doubt", action="store_true")
    a = a.parse_args()
    if a.publish:
        print("wrote", publish(a.key, a.variant, a.fold))
    elif a.doubt:
        d = write_doubt(a.key, a.variant, a.fold)
        print(pd.DataFrame({**{k: np.sqrt(np.diag(c)) for k, c in d["doubt"].items()}, "share of the swings' lift": d["share"]}, NAMES).T.round(3).to_string())
    else:
        print(run(a.key, a.variant, a.fold, a.rounds, a.probes, a.start, a.hold, a.way)[2].round(3).to_string(index=False))
