"""Priors of the ball model, sized from the training deliveries alone.

    python -m models.intl.priors test size3crease y2015 [--rounds 8] [--probes 6] [--start FILE] [--hold]
    python -m models.intl.priors test size3crease h2019a --doubt          (what else goes with that run's sizes: see `write_doubt`)
    python -m models.intl.priors test size3crease h2019a --publish        (that run's sizes into static/priors_test.json, for the build)

A coefficient row holds ten log-odds against a dot ball (wide ... six), one per outcome. Every block of rows (batters, grounds, a host's
years, ...) is taken as draws from one normal distribution with mean zero, and the ridge on the block is the inverse of that distribution's
covariance: a full 10 x 10 matrix, so a man's fours tell the fit something about his sixes. A random walk has such a matrix for its steps.

The covariances are the ones that make the training data most likely (Laplace approximation). Each round fits the model, reads off what the
data say of every row and how surely, and gives each block the covariance under which those rows are most likely (see `resize`; walks:
`resize_walks`), until the sizes stay where they are. No held-out ball is read, so there is nothing to tune: how much to believe a batter, a
ground or a year comes out of the data. The model needs an overall level of its own (lam["lv"]): with every block drawn to zero, the base
rates would end up in one of them and pass for its spread.

Old deliveries fade: they enter the fit with a weight below one. That is not the same as fewer deliveries. A man's hundred balls at a weight of
a half pull on him like fifty, but what they say of him is as sure as a hundred. A prior that takes them for fifty believes the man less than
it should, and sizes worked out so come out too small (until 24 December 2026 they did: a batter's own spread in getting out at 0.07 in ODIs,
not 0.13). So a row's prior counts for as much as its deliveries do on average (`fading`), as if the whole of it had faded with them.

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
from scipy import sparse
from scipy.linalg import cho_factor, cho_solve, eigh, solve_triangular
from scipy.optimize import minimize
from scipy.sparse.csgraph import connected_components

from models.intl.config import AHEAD, CLASSES, PAST, STATIC
from models.intl.fit import DISMISSED, EXTRAS, RANDOM, RW_BLOCKS, RWFitter, careers, predict_eta, rw_walk
from models.ipl.fit import FREE, REF, _softmax_grad, _xw

# what a ball's rates owe to the state of the match and to the kind of men facing each other, not to who or where they are
SITUATION = ("level", "io", "ipw", "cell", "bf", "wk", "rbf", "chase", "chase_w", "chase_hi", "ev", "spin_ov", "rules", "since", "pair", "farm", "had", "mark", "fresh", "stumps", "mo",
             "mo_spin", "lead3", "setup", "toss", "pos12", "need4", "rr4", "spell", "tail", "sub", "sub_lhb", "sub_ph", "bat_role", "bowl_role")
KM = len(FREE)
NAMES = [CLASSES[k] for k in FREE]
GROUPS = [[k for k in range(KM) if k not in DISMISSED and k not in EXTRAS], DISMISSED, EXTRAS]   # runs, dismissals, extras
OWN = 2.0               # rows' worth of belief that a block's outcomes move apart from one another, and as far as others of their kind: men, sides
                        # and grounds left out of the sizing were likelier under it than under 8 (ODIs before 2019: by 55 log points) or more
FEW = 5                 # a part of fewer rows keeps the size it is given
SMALL, LARGE = 1e-3, 5.0   # bounds of a standard deviation, in log-odds
USUAL, RANGE, ALIKE = 0.1, 0.8, 0.5     # the spreads there are, in log-odds (`spreads`)
LEAST = 0.02            # below this one is next to nothing: it may leap from there, however small it was
OPEN, VARIES, APART = 0.88, 0.15, 0.035     # what the deliveries say of a part's rows with every other row held is this much too much: the other rows take
                        # their share. Worked out exactly for the ones of ODIs: 0.79 to 0.96 for six walks. Measured with many probes: 0.89, give or take 0.05,
                        # for the parts of which the deliveries say most, less for the small ones (VARIES), and the outcomes of a part differ by 0.035 (APART)
STALE = 0.02            # how far such a ratio may have moved since it was measured at other sizes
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


@nb.njit(fastmath=True)
def _match(days, zp, zi, rp, ri, rv, P, R, seat, spot, S, h, T, Q, g, E, F, D, u):
    """The curvature and the score that one match's deliveries `days` give its swings and some rows of interest, all outcomes together. zp, zi:
    the swings each delivery is in; rp, ri, rv: its rows; P, R: its rates and what happened less that. seat: a swing's place, or -1 - its place
    among the leaves; spot: a row's place. S (swings by swings), h: the swings'; T (rows by swings), Q, g: the rows'; D, u: the leaves'; E, F: the
    leaves by the swings and by the rows."""
    K = P.shape[1]
    C = np.empty((K, K))
    for i in days:
        for a in range(K):
            for b in range(K):
                C[a, b] = -P[i, a] * P[i, b]
            C[a, a] += P[i, a]
        leaf = -1
        for j in range(zp[i], zp[i + 1]):
            if seat[zi[j]] < 0:
                leaf = -1 - seat[zi[j]]
        if leaf >= 0:
            D[leaf] += C
            u[leaf] += R[i]
        for j in range(zp[i], zp[i + 1]):
            s = seat[zi[j]]
            if s >= 0:
                h[s] += R[i]
                if leaf >= 0:
                    E[leaf, s] += C
                for jj in range(zp[i], zp[i + 1]):
                    t = seat[zi[jj]]
                    if t >= 0:
                        for a in range(K):
                            for b in range(K):
                                S[s, a, t, b] += C[a, b]
        for j in range(rp[i], rp[i + 1]):
            r, v = spot[ri[j]], rv[j]
            Q[r] += v * v * C
            g[r] += v * R[i]
            if leaf >= 0:
                F[leaf, r] += v * C
            for jj in range(zp[i], zp[i + 1]):
                t = seat[zi[jj]]
                if t >= 0:
                    for a in range(K):
                        for b in range(K):
                            T[r, a, t, b] += v * C[a, b]


@nb.njit(fastmath=True)
def _leaves(D, u, E, F, S, h, T, Q, g):
    """Averages the leaves out of what `_match` has gathered (their priors are in D and u already): swings that share no delivery with one another,
    so each is a small system of its own."""
    K = D.shape[1]
    for l in range(len(D)):
        M, q, r = np.linalg.inv(D[l]), [0] * 0, [0] * 0
        for s in range(len(S)):
            if E[l, s, 0, 0] != 0.0:
                q.append(s)
        for s in range(len(Q)):
            if F[l, s, 0, 0] != 0.0:
                r.append(s)
        e, f = np.empty((K, K * len(q))), np.empty((K, K * len(r)))
        for i, s in enumerate(q):
            e[:, i * K:i * K + K] = E[l, s]
        for i, s in enumerate(r):
            f[:, i * K:i * K + K] = F[l, s]
        Me, Mu = np.dot(M, e), np.dot(M, u[l])
        ee, fe, ff, eu, fu = np.dot(e.T, Me), np.dot(f.T, Me), np.dot(f.T, np.dot(M, f)), np.dot(e.T, Mu), np.dot(f.T, Mu)
        for i, s in enumerate(q):
            h[s] -= eu[i * K:i * K + K]
            for j, t in enumerate(q):
                for a in range(K):
                    for b in range(K):
                        S[s, a, t, b] -= ee[i * K + a, j * K + b]
        for i, s in enumerate(r):
            g[s] -= fu[i * K:i * K + K]
            Q[s] -= ff[i * K:i * K + K, i * K:i * K + K]
            for j, t in enumerate(q):
                for a in range(K):
                    for b in range(K):
                        T[s, a, t, b] -= fe[i * K + a, j * K + b]


# %% the fitter
def fading(X, w):
    """How much each row of coefficients counts: the mean weight of its deliveries, each counted with its weight, sum w^2 x^2 / sum w x^2.
    With d deliveries' worth of weight in a row, d over this is how many deliveries' worth of knowledge it holds (Kish's effective number)."""
    return mean_weight(X, w, w)


def mean_weight(X, w, by=None):
    """The mean weight of each row's deliveries; by: how much each of them counts in it (1)."""
    long = np.diff(X.indptr)
    v = X.data.astype(float) ** 2 * (1.0 if by is None else np.repeat(by, long))
    all_ = np.bincount(X.indices, v, X.shape[1])
    return np.where(all_ > 0, np.bincount(X.indices, v * np.repeat(w, long), X.shape[1]) / np.maximum(all_, 1e-300), 1.0)


class Part:
    """Rows that share a prior: a block's ridge rows, or the steps of its walk (prev: the row each one steps from, -1 for zero). left: how much
    of the row it hangs on is in a row (all of it in a walk); what is new then has 1 - left^2 of the variance (`Careers`).

    s: how much a row counts (`fading`; an old match holds its swing down as loosely as it pulls on the rest). It multiplies the inverse
    covariance. The steps of a walk all count in full."""

    def __init__(self, name, ix, prev, s, cov, left=None):
        self.name, self.ix, self.prev, self.s, self.left = name, ix, prev, s, left
        self.set(cov)
        if prev is not None:
            self.on = np.flatnonzero(prev >= 0)
            self.from_ = prev[self.on]
            self.keep = np.ones((len(self.on), 1)) if left is None else left[self.on][:, None]
        self.room = np.ones(len(ix)) if left is None else 1.0 - left ** 2

    def set(self, cov):
        self.cov = 0.5 * (cov + cov.T)
        self.prec = np.linalg.inv(self.cov)

    def of(self, W):
        V = W[self.ix]                                          # a copy
        if self.prev is not None:
            V[self.on] -= self.keep * W[self.from_]
        return V

    def add(self, G, V):
        """G += the transpose of `of`, applied to V. Rows are distinct inside a part."""
        G[self.ix] += V
        if self.prev is not None:
            G[self.from_] -= self.keep * V[self.on]

    def alone(self, H, E):
        """The share of the prior's variance the data take away when every other row is known, by row and outcome, and the same as probes E (probes,
        rows, outcomes) see it. H: what the data say of each row of the design (rows, outcomes, outcomes)."""
        V, var = np.linalg.inv(self.prec + H[self.ix] / self.s[:, :, None]), np.diag(self.cov)
        return 1.0 - np.einsum("jaa->ja", V) / var, (E @ self.cov - np.einsum("jab,pjb->pja", V, E)) * E / var

    def draw(self, rng, W):
        """Fill the part's rows of W with draws from their prior. A row that hangs on another starts from what that one is in W."""
        W[self.ix] = rng.standard_normal((len(self.ix), KM)) * np.sqrt(self.room)[:, None] @ np.linalg.cholesky(self.cov).T
        for i, r in zip(self.on, self.from_) if self.prev is not None else ():
            W[self.ix[i]] += (1.0 if self.left is None else self.left[i]) * W[r]


class Careers(Part):
    """Men who change (config.PAST): the half of each man's level that stays, and the half that comes and goes, a row a year. Both have the part's
    covariance."""

    def __init__(self, blocks, name, fade, count, cov):
        (o, ids, _), (o2, labels, _) = blocks[PAST[name]], blocks[name]
        self.man, self.year, self.last, self.after = careers(blocks, name, fade)
        self.n, self.fade, at = len(ids), fade, np.arange(len(labels))
        self.place = at - np.flatnonzero(self.last)[np.cumsum(self.last) - 1]
        ix, left = np.r_[o + np.arange(self.n), o2 + at], np.r_[np.zeros(self.n), np.where(self.last, 0.0, self.after)]
        super().__init__("ridge_" + PAST[name], ix, np.r_[np.full(self.n, -1), np.where(self.last, -1, o2 + at - 1)],
                         (count[ix] / (1.0 - left ** 2))[:, None], cov, left)

    def laid(self, v):
        """Values of the years, laid out by man and year."""
        out = np.zeros((self.n, self.place.max() + 1))
        out[self.man, self.place] = v
        return out

    def through(self, J):
        """What information J on the level of each year can tell of a man: his years' levels, in units of the part's variance and each times
        root = J ** 0.5, have the covariance U diag(e) U'."""
        root, y = self.laid(np.sqrt(np.maximum(J, 0.0))), self.laid(self.year)
        e, U = np.linalg.eigh(root[:, :, None] * (1.0 + np.exp(-np.abs(y[:, :, None] - y[:, None]) / self.fade)) * root[:, None])
        return np.maximum(e, 0.0), U, root

    def alone(self, H, E):
        """As for other parts, but a man's rows are known or not known together."""
        n, at, y, L = np.bincount(self.man, minlength=self.n), self.laid(np.arange(len(self.year))).astype(int), self.laid(self.year), root(self.cov)
        K, s, var = L @ H[self.ix[self.n:]] @ L, np.sqrt(self.s[:, 0]), np.diag(self.cov)
        share, seen = np.zeros((len(self.ix), KM)), np.zeros_like(E)
        for T in np.unique(n[n > 0]):                               # men with equally many years, all at once
            m = np.flatnonzero(n == T)
            i, t = at[m, :T], y[m, :T]
            rows = np.c_[m, self.n + i]
            # a year's level is his own row and what is left of every year before it: B maps his rows, each in units of its prior, to those levels
            B = np.concatenate([np.ones((len(m), T, 1)), np.tril(np.exp(-np.abs(t[:, :, None] - t[:, None]) / self.fade))], 2) / s[rows][:, None]
            J = np.einsum("mta,mtb,mtcd->macbd", B, B, K[i]).reshape(len(m), (T + 1) * KM, -1)
            V = np.linalg.inv(np.eye((T + 1) * KM) + J).reshape(len(m), T + 1, KM, T + 1, KM)
            V = np.einsum("ca,mrasb,bd->mrcsd", L, V, L, optimize=True)
            share[rows] = 1.0 - np.einsum("mrcrc->mrc", V) / var
            seen[:, rows] = (E[:, rows] @ self.cov - np.einsum("mrcsd,pmsd->pmrc", V, E[:, rows], optimize=True)) * E[:, rows] / var
        return share, seen

    def unsure(self, J):
        """The variance left of every man's level to come, given information J (years, outcomes) on the levels of his years."""
        out, y = np.empty((self.n, KM)), self.laid(self.year)
        for k, v in enumerate(np.diag(self.cov)):
            e, U, root = self.through(J[:, k])
            z = np.einsum("mts,mt->ms", U, root * (1.0 + np.exp(-(y - 0.5 + AHEAD) / self.fade)))
            out[:, k] = 2.0 * v - v * v * (z * z / (1.0 + v * e)).sum(1)
        return out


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
        own, self.count, self.weight = self.swing, fading(X, w), mean_weight(X, w)
        past = {PAST[b]: b for b in PAST if b in D.blocks}
        for name, (o, labels, key) in D.blocks.items():
            ix = o + np.flatnonzero(~walked[o:o + len(labels)])
            j = np.flatnonzero(blk == name) if name in RW_BLOCKS else []
            if name in past:                                    # men's own rows and their years are one part
                cov = (priors or {}).get("ridge_" + name)
                self.parts.append(Careers(D.blocks, past[name], lam["fade"], self.count, np.eye(KM) / lam[key] if cov is None else np.asarray(cov, float)))
            if name in past or name in PAST:
                continue
            for what, r, p in (("ridge_", ix, None), ("walk_", cur[j], prev[j]) if len(j) else ("", [], None)):
                if len(r):
                    s = self.count[r] if p is None else np.ones(len(r))
                    cov = (priors or {}).get(what + name)
                    pen = self.pen[r[0]] / own[r[0]] if p is None else self.rw_l[j[0]]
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
                H[q.from_] += (q.s[q.on] * q.keep ** 2)[:, :, None] * q.prec
        return H

    def hessian_diag(self):
        """How surely each coefficient is known, the others held; in the rows of men who change, their level in the matches to come."""
        h = np.einsum("jaa->ja", self.row_curves(self.W)).copy()
        men = [q for q in self.parts if isinstance(q, Careers)]
        data = np.einsum("jaa->ja", self.row_curves(self.W, prior=False)) / self.count[:, None] if men else None
        for q in men:
            h[q.ix[:q.n]] = 1.0 / q.unsure(data[q.ix[q.n:]])
        return h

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
        V = np.linalg.inv(self.row_curves(W)) * self.count[:, None, None]     # see Part.s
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
    deliveries they have in common overlap, scaled to the outcome's own curvature, and their priors, walks included. A walk goes in as a
    whole, by what the deliveries say of it as a whole: where its steps are small each level hangs on its neighbours, as good as settled
    by its prior, and all of them are still free to move together. Left out, such a chain is what a solver takes longest to move, and the
    sizes of the yearly walks once rested on probes that had not."""

    def __init__(self, fitr, W, most=None):
        P, most = fitr.row_curves(W), SHARED if most is None else most
        own, self.inv = np.einsum("jaa->ja", P).copy(), np.linalg.inv(P)
        X, n = fitr.X, np.bincount(fitr.X.indices, minlength=fitr.p)
        prior, held, first = np.zeros((fitr.p, KM)), np.zeros((fitr.p, KM)), np.arange(fitr.p)
        for q in fitr.parts:
            a, walk = q.s * np.diag(q.prec), q.prev is not None and q.left is None
            on = q.prev < 0 if walk else slice(None)
            prior[q.ix] += a
            held[q.ix[on]] += a[on]                     # what ties a row, or a walk, to zero rather than one level to the next
            if q.prev is not None:
                prior[q.from_] += a[q.on] * q.keep ** 2
                held[q.from_] += 0.0 if walk else a[q.on] * q.keep ** 2
            for i, j in zip(q.ix[q.on], q.from_) if walk else ():       # in time order: every level goes with the first of its chain
                first[i] = first[j]
        data = np.maximum(own - prior, 0.0)
        whole = lambda v: np.stack([np.bincount(first, v[:, a], minlength=fitr.p) for a in range(v.shape[1])], 1)[first]
        n, said = whole(n[:, None])[:, 0], whole(data)
        much = np.where(n >= max(OFTEN * fitr.n, 2), n * (said / np.maximum(said + whole(held), 1e-300)).mean(1), 0.0)     # deliveries, less
        self.ix = np.sort(np.argsort(-much, kind="stable")[:most])                          # what the prior has settled before them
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
                    i, j, v, keep = i[q.on], at[q.from_], v[q.on], q.keep[:, 0]
                    for to, back, one in ((j, j, keep ** 2), (i, j, -keep), (j, i, -keep)):
                        on = (to >= 0) & (back >= 0)
                        np.add.at(A, (to[on], back[on]), (one * v)[on])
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
    """Draws of the coefficients' errors: how far a fit like this one lands from the truth. Each solves the curvature against noise: every
    delivery's outcome drawn again, and every row drawn from its prior, both pulling as hard as they do in the fit (their weight, `Part.s`).
    With weights of one the errors have the inverse curvature for covariance. A delivery that counts half pulls half as hard but is no noisier
    than another, so with fading weights they are smaller than that. The solution has to be right in every part but the swings' (thousands of
    rows, each nearly alone, which are right long before)."""
    C, rng = Curvature(fitr, W), np.random.default_rng(seed)
    cum, at, w = C.P.cumsum(1), np.arange(fitr.n), np.asarray(fitr.w, float)[:, None]
    L = [np.linalg.cholesky(q.prec).T for q in fitr.parts]
    for _ in range(draws):
        G, z = -C.P, np.zeros((fitr.p, KM))
        u = rng.random((fitr.n, 1))
        k, dot = (cum > u).argmax(1), cum[:, -1] <= u[:, 0]
        G[at[~dot], k[~dot]] += 1.0
        G *= w
        z += fitr.pull(G)
        for q, l in zip(fitr.parts, L):
            q.add(z, q.s * np.sqrt(q.room)[:, None] * (rng.standard_normal((len(q.ix), KM)) @ l))
        yield C.solve(z, tol=tol, most=most, need=np.array([q.name[6:] not in RANDOM for q in fitr.parts]))[0]


def doubt(fitr, f, draws=24, years=2.0, seed=0):
    """What the fit does not know, split as the simulator draws a day: {match, side, bat, bowl: covariance across the outcomes}. f: the
    deliveries of the fit. Its errors on those of the last `years` are averaged over a match, a side's batting in it, a man's own
    deliveries against his side's, and a bowler's against theirs. A match still to come is also a season on: one more step of the host's
    walk and of the calendar's."""
    W, fitr.lift = getattr(fitr, "given", fitr.W), getattr(fitr, "lifted", None)      # what is known rests on the averaged rates
    late = np.flatnonzero((f["date"] > f["date"].max() - pd.Timedelta(days=round(365.25 * years))).to_numpy())
    g = f.iloc[late]
    (X, new), code = to_come(fitr, fitr.X[late]), lambda *c: pd.factorize(pd.Series(list(zip(*[g[x].astype(str) for x in c])), dtype=object))[0]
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
        elif isinstance(q, Careers):
            out[q.name[len("ridge_"):]] += new[q.name[len("ridge_"):]] * q.cov
    return out


def to_come(fitr, X):
    """(Deliveries of the fit as if they were still to be bowled, {men: the share of what comes and goes in them that is new by then}): each man
    has what will be left of his last year, not the year they were bowled in."""
    to, left, new = np.arange(fitr.p), np.ones(fitr.p), {}
    for q in fitr.parts:
        if isinstance(q, Careers):
            his = np.flatnonzero(q.last)[np.cumsum(q.last) - 1]
            to[q.ix[q.n:]], left[q.ix[q.n:]] = q.ix[q.n:][his], q.after[his]
            n = np.bincount(X.indices, minlength=fitr.p)[q.ix[q.n:]]
            new[q.name[len("ridge_"):]] = float(n @ (1.0 - q.after[his] ** 2) / max(n.sum(), 1))
    X = X.copy()
    X.data = X.data * left[X.indices].astype(X.data.dtype)
    X.indices = to[X.indices].astype(X.indices.dtype)
    return X, new


# %% sizing one part, given everything else
def root(A, power=0.5):
    v, U = np.linalg.eigh(0.5 * (A + A.T))
    return (U * np.maximum(v, 1e-14) ** power) @ U.T


def left_open(r, se):
    """What a part's rows say with everything open over what they say with the rest known, by outcome, from measured ratios and their standard
    errors. Where the spread is small the probes cannot tell a share of two per cent from none or from four, but the outcomes of a part have much
    the same ratio: they are drawn to a common one, itself drawn to OPEN, as far as the probes leave it unsettled. It cannot be above one."""
    k = 1.0 / (se ** 2 + APART ** 2)
    one = (k @ r + OPEN / VARIES ** 2) / (k.sum() + 1.0 / VARIES ** 2)
    return np.clip((r / se ** 2 + one / APART ** 2) / (1.0 / se ** 2 + 1.0 / APART ** 2), 0.1, 1.0)


def informed(part, H, ratio):
    """What the data say of each row of a part: its information (rows, 10, 10) in units where the prior is the part's covariance.

    H is the information there would be if every other row were known: the data's own curvature of every row, or `across`. It is scaled outcome
    by outcome until the prior gives way to it, on average over the rows, as far as it does with nothing known: `ratio` times as far (`shares`)."""
    I = H[part.ix] / part.s[:, :, None]
    s, var = part.s[:, 0] / part.s.sum(), np.diag(part.cov)
    alone = np.clip(1 - np.einsum("j,jaa->a", s, np.linalg.inv(part.prec + I)) / var, 1e-9, 1 - 1e-6)
    want = np.clip(alone * ratio, 1e-9, 0.995)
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


def sets_of(fitr, R):
    """The swings `R` (rows of the design) that share deliveries, a match's as a rule: (their places in R, set by set; the design's columns R)."""
    Z = fitr.X[:, R].tocsr().astype(float)
    m = connected_components(Z.T @ Z, directed=False)[1]
    return np.split(np.argsort(m, kind="stable"), np.flatnonzero(np.diff(np.sort(m))) + 1), Z


def evidence(fitr, W, rows):
    """What the deliveries say of the coefficients `rows`, outcome by outcome, with the other rows held at W: yields (J, b), where J x = b gives
    the values that make them most likely and J is how surely they say it. The swings are averaged out, a match at a time, so that a thousand
    balls of one day do not pass for a thousand looks at a year. Every delivery counts in full, however old."""
    P, swings = fitr.probs(W), [q for q in fitr.parts if q.name[6:] in RANDOM]
    R, X = np.concatenate([q.ix for q in swings]) if swings else np.zeros(0, int), fitr.X[:, rows].tocsr().astype(float)
    sets, Z = sets_of(fitr, R) if swings else ([], None)
    for k in range(KM):
        d, score = P[:, k] * (1.0 - P[:, k]), (fitr.y == FREE[k]) - P[:, k]
        D, b = sparse.diags(d), X.T @ score
        J = (X.T @ D @ X).toarray()
        if len(R):
            A, B = (Z.T @ D @ Z).tocsr(), (X.T @ D @ Z).tocsc()
            held, c = np.concatenate([np.full(len(q.ix), 1.0 / q.cov[k, k]) for q in swings]), Z.T @ score + A @ W[R, k]
            b += B @ W[R, k]
            for i in sets:
                S, T = A[i][:, i].toarray(), B[:, i]
                on = np.unique(T.indices)
                if len(on):
                    S[np.diag_indices(len(i))] += held[i]
                    T = T[on].toarray()
                    V = cho_solve(cho_factor(S, lower=True, check_finite=False), np.column_stack([T.T, c[i]]), check_finite=False)
                    J[np.ix_(on, on)] -= T @ V[:, :-1]
                    b[on] -= T @ V[:, -1]
        J = 0.5 * (J + J.T)
        yield J, b + J @ W[rows, k]


def across(fitr, W, rows):
    """What the deliveries say of each of `rows` by itself, in all outcomes together, every other row held at W: (I, g). I (rows, 10, 10) is how
    surely they say it, and W[rows] + I^-1 g is what they say. The swings are averaged out as in `evidence`, but the ten outcomes of a swing
    together: taken one at a time, a day on which all of them were up would look like ten witnesses to a man who is up in all of them."""
    P, X = fitr.probs(W), fitr.X[:, rows].tocsr().astype(float)
    R = -P
    hit = np.flatnonzero(np.isin(fitr.y, FREE))
    R[hit, np.searchsorted(FREE, fitr.y[hit])] += 1.0
    swings, I, G = [q for q in fitr.parts if q.name[6:] in RANDOM], np.zeros((len(rows), KM, KM)), np.zeros((len(rows), KM))
    none, all_ = np.zeros(0, int), np.zeros(len(rows), int)
    if not swings:
        all_[:] = np.arange(len(rows))
        _match(np.arange(fitr.n), np.zeros(fitr.n + 1, int), none, X.indptr, X.indices, X.data, P, R, none, all_, *(np.zeros(v) for v in (
            (0, KM, 0, KM), (0, KM), (len(rows), KM, 0, KM))), I, G, *(np.zeros(v) for v in ((0, 0, KM, KM), (0, len(rows), KM, KM), (0, KM, KM), (0, KM))))
        return I, G
    leaf = max(swings, key=lambda q: len(q.ix))                 # the most numerous kind goes first, each by itself
    at, kind = np.concatenate([q.ix for q in swings]), np.repeat(np.arange(len(swings)), [len(q.ix) for q in swings])
    sets, Z = sets_of(fitr, at)
    prec, leaves = np.stack([q.prec for q in swings]), kind == swings.index(leaf)
    pull, seat = np.einsum("jab,jb->ja", prec[kind], W[at]), np.empty(len(at), int)
    first, whose = np.full(fitr.n, -1), np.empty(len(at), int)
    for m, i in enumerate(sets):
        whose[i], a, b = m, i[~leaves[i]], i[leaves[i]]
        seat[a], seat[b] = np.arange(len(a)), -1 - np.arange(len(b))
    some = np.flatnonzero(np.diff(Z.indptr))
    first[some] = whose[Z.indices[Z.indptr[some]]]              # the set each delivery belongs to; -1: it is in no swing
    order = np.argsort(first, kind="stable")
    ends = np.searchsorted(first[order], np.arange(-1, len(sets) + 1))
    for m in range(-1, len(sets)):
        days, i = order[ends[m + 1]:ends[m + 2]], sets[m] if m >= 0 else none
        on = np.unique(np.concatenate([X.indices[X.indptr[d]:X.indptr[d + 1]] for d in days])) if len(days) else none
        if not len(on):
            continue
        a, b, n = i[~leaves[i]] if len(i) else none, i[leaves[i]] if len(i) else none, len(on)
        all_[on] = np.arange(n)
        S, h, T, Q, g, E, F, D, u = (np.zeros(v) for v in ((len(a), KM, len(a), KM), (len(a), KM), (n, KM, len(a), KM), (n, KM, KM), (n, KM),
                                                           (len(b), len(a), KM, KM), (len(b), n, KM, KM), (len(b), KM, KM), (len(b), KM)))
        _match(days, Z.indptr, Z.indices, X.indptr, X.indices, X.data, P, R, seat, all_, S, h, T, Q, g, E, F, D, u)
        for x, V, v in ((b, D, u), (a, S, h)):
            for j, z in enumerate(x):
                V[(j, slice(None), j) if V.ndim == 4 else j] += prec[kind[z]]
                v[j] -= pull[z]
        _leaves(D, u, E, F, S, h, T, Q, g)
        if len(a):
            L = cho_factor(S.reshape(len(a) * KM, -1), lower=True, overwrite_a=True, check_finite=False)[0]
            V = solve_triangular(L, np.column_stack([T.reshape(n * KM, -1).T, h.ravel()]), lower=True, overwrite_b=True, check_finite=False)
            v = V[:, :-1].T.reshape(n, KM, -1)
            Q -= v @ v.transpose(0, 2, 1)
            g -= v @ V[:, -1]
        I[on] += Q
        G[on] += g
    return 0.5 * (I + I.transpose(0, 2, 1)), G


def spreads(ll):
    """Each outcome's variance by itself, from how likely each size makes the deliveries (ll: sizes, outcomes) and what is known of spreads
    beforehand. Of the 91 parts of the ODI and Test designs that the deliveries settle, nine in ten have a spread between 0.025 and 0.3 and half one
    between 0.05 and 0.15, and the outcomes of a kind (runs, dismissals, extras) are much alike in it. So a kind has a common size, log-normal about USUAL
    (RANGE: the standard deviation of its log), and the log of an outcome's ratio to it has a t distribution with 3 degrees of freedom (ALIKE:
    its scale): a factor two in the spread is little, and a factor ten costs not much more than five.

    The answer is the middle of what is left possible, the median, and not the likeliest size. Where the deliveries say much the two are the same.
    Where they say little the likeliest is nothing at all, or something by chance: how far ODI bowlers differ in taking wickets came out at 0.002
    with one set of random probes and at 0.062 with another, and at 0.035 or 0.056 the fit looked equally right. On made-up seasons with steps of
    0.025 the likeliest size came out at 0.033 to 0.052 for runs and 0.052 to 0.078 for wickets, the median at 0.022 to 0.033 and 0.038 to 0.062;
    with steps of 0.08 and 0.25 the two agree. Worked out on a grid, so neither a flat likelihood nor
    the size a block starts from can hold it back."""
    out, usual = np.zeros(KM), -0.5 * ((0.5 * LV - np.log(USUAL)) / RANGE) ** 2
    near = -2.0 * np.log1p(((LV[:, None] - LV) / (2 * ALIKE)) ** 2 / 3)                                                 # (sizes, common sizes)
    near -= np.log(np.exp(near).sum(0))
    for g in GROUPS:
        z = ll[:, g][:, :, None] + near[:, None, :]                                                                     # (sizes, outcomes, common sizes)
        top = z.max(0)
        both = top + np.log(np.exp(z - top).sum(0))                                                                     # of an outcome, by the common size
        w = usual + both.sum(0)
        w = np.exp(w - w.max())
        p = np.exp(z - both) @ (w / w.sum())
        out[g] = [np.exp(np.interp(0.5, np.cumsum(q) - 0.5 * q, LV)) for q in p.T]
    return out


def most_likely(apart, tell, own, steps=40):
    """The covariance under which a part's rows are most likely, by Fisher scoring with step halving. It starts from `apart` and is drawn there
    with `own` rows' worth of belief. tell(C, L, Li), with the roots of C and of its inverse: the log-likelihood; the sum over the rows of what
    they come out as, squared, less the prior minus the posterior covariance; and the sum of K x K over the pairs of rows, K being how far two
    rows are pinned down together, as a share of the prior. The last two in the units of L."""
    def score(C):
        L, Li = root(C), root(C, -0.5)
        ll, M, G = tell(C, L, Li)[:3]
        away = Li @ apart @ Li
        return ll - 0.5 * own * (np.linalg.slogdet(C)[1] + np.trace(away)), M + own * (away - np.eye(KM)), G, L
    C, now = apart, score(apart)
    for _ in range(steps):
        ll, M, G, L = now
        A = G.reshape(KM, KM, KM, KM).transpose(0, 3, 1, 2).reshape(KM * KM, KM * KM) + own * np.eye(KM * KM)   # D[b, c] -> sum of (K D K)[a, d]
        D = np.linalg.solve(A, M.ravel()).reshape(KM, KM)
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
    return C


def resize(part, W, H, ratio, own=OWN):
    """A part's next covariance: the most likely one given what the data say of each row.

    A block of a few rows cannot say how ten outcomes move together, or even how far each one does. So the outcomes are first sized apart
    (`spreads`), and the matrix is then drawn to those variances with `own` rows' worth of belief. What the data say of a row leans on the
    present size of the other blocks, so no spread changes by more than a factor two a round."""
    I, s, U0 = informed(part, H, ratio), part.s[:, 0], part.of(W)
    B = np.einsum("jab,jb->ja", I + part.prec, U0)
    d = np.maximum(np.einsum("jaa->ja", I), 1e-12)

    def tell(C, L, Li):
        ll, S, R, V = fitted(I, B, s, C)
        K = (np.eye(KM) - Li @ V @ Li).reshape(len(s), -1)
        return ll, Li @ (S - R) @ Li, (s[:, None] * K).T @ K
    return at_most_double(part.cov, most_likely(np.diag(spreads(by_row(d, U0 * (d + 1 / np.diag(part.cov)), s))), tell, own))


def at_most_double(old, new):
    """`new`, but with no spread less than half or more than twice what it is under `old`, in any direction. One that starts at next to nothing
    may grow to twice `LEAST`: doubled round by round it would not have come far when the others are at rest."""
    for start, limit in ((old + LEAST ** 2 * np.eye(KM), lambda v: np.minimum(v, 4.0)), (old, lambda v: np.maximum(v, 0.25))):
        L, Li = root(start), root(start, -0.5)
        v, U = np.linalg.eigh(Li @ new @ Li)
        new = L @ (U * limit(v)) @ U.T @ L
    return new


def resize_walks(fitr, W, hold=(), own=OWN, sweeps=12):
    """{part: (next covariance, share of the prior's variance the data take away)} for the steps of every walk and for the rows its chains start
    with. A step cannot be weighed by itself, as `resize` does with a row: what the data say of it leans on the steps before and after it, on
    the other walks and on the matches of the year, which differ far more from one another than years do. On made-up walks that came out at
    three to seven times the truth. But all the walks of a design have a few hundred levels, so how likely the deliveries are can be worked
    out for any sizes (`evidence`), and the sizes that make them most likely are found one part after another, until none moves. `evidence` holds
    the men, sides and grounds, who take their share of what changes from year to year: OPEN of what it says of a level is left. How the outcomes
    move together comes from the fitted steps, with beliefs as in `resize`."""
    blocks = [q.name[5:] for q in fitr.parts if q.prev is not None and q.left is None]
    if not blocks:
        return {}
    rows = fitr.rows(blocks)
    at, n = np.full(fitr.p, -1), len(rows)
    at[rows] = np.arange(n)
    parts, held = [], np.zeros((KM, n, n))
    seen = [(OPEN * J, b - (1.0 - OPEN) * (J @ W[rows, k])) for k, (J, b) in enumerate(evidence(fitr, W, rows))]
    for q in fitr.parts:
        if q.name.partition("_")[2] in blocks:
            D = np.zeros((len(q.ix), n))
            D[np.arange(len(q.ix)), at[q.ix]] = 1.0
            if q.prev is not None:
                D[q.on, at[q.from_]] -= 1.0
            if len(q.ix) >= FEW and q.name not in hold:
                parts.append((q, D, D.T @ D))
            else:
                held += np.einsum("ia,i,ib->ab", D, q.s[:, 0], D) * np.diag(q.prec)[:, None, None]
    var = {q.name: np.diag(q.cov).copy() for q, _, _ in parts}
    rest = lambda k, but=None: seen[k][0] + held[k] + sum(N / var[q.name][k] for q, _, N in parts if q is not but) + 1e-9 * np.eye(n)
    for _ in range(sweeps):
        moved = 0.0
        for q, D, N in parts:
            ll = np.empty((len(LV), KM))
            for k in range(KM):
                e, U = eigh(N, rest(k, q), check_finite=False)      # directions in which both what the data say and the steps are plain sums
                e, c = np.maximum(e, 0.0), (U.T @ seen[k][1]) ** 2
                t = e * np.exp(-LV)[:, None]
                ll[:, k] = 0.5 * ((c / (1.0 + t)).sum(1) - np.log1p(t).sum(1) - len(D) * LV)
            new = spreads(ll)
            moved = max(moved, 0.5 * np.abs(np.log(new / var[q.name])).max())
            var[q.name] = new
        if moved < 0.03:
            break
    V = [np.linalg.inv(rest(k)) for k in range(KM)]
    x, out = np.stack([v @ b for v, (_, b) in zip(V, seen)], 1), {}
    for q, D, _ in parts:
        v, m = var[q.name], len(D)
        g = np.clip(1.0 - np.array([np.einsum("ij,jk,ik->", D, V[k], D) for k in range(KM)]) / (m * v), 1e-6, 1.0)
        out[q.name] = together(D @ x, v, g, own), g
    return out


def by_career(part, I, B):
    """`tell` for `most_likely`, for men who change: how likely the levels of their years are, when the deliveries say I x = B of them (years,
    outcomes). A man's years are weighed as a whole: they have the part's covariance across the outcomes, times 1 + exp(-years apart / fade)
    across the years. The last value it returns: how far the years are pinned down, as a share of the prior, summed (units of L)."""
    groups, at, y = [], part.laid(np.arange(len(I))).astype(int), part.laid(part.year)
    n = np.bincount(part.man, minlength=part.n)
    for T in np.unique(n[n > 0]):                               # men with equally many years, all at once
        i, t = at[n == T, :T], y[n == T, :T]
        A = np.linalg.cholesky(1.0 + np.exp(-np.abs(t[:, :, None] - t[:, None]) / part.fade))
        groups.append((T, len(i), i.ravel(), A.transpose(0, 2, 1), (A[:, :, :, None] * A[:, :, None]).reshape(-1, T, T * T).transpose(0, 2, 1)))

    def tell(C, L, Li):
        ll, M, G, know, K, c = 0.0, np.zeros((KM, KM)), np.zeros((KM * KM, KM * KM)), np.zeros((KM, KM)), (L @ I @ L).reshape(-1, KM * KM), B @ L
        for T, m, i, A, pairs in groups:
            S = (pairs @ K[i].reshape(m, T, -1)).reshape(m, T, T, KM, KM).transpose(0, 1, 3, 2, 4).reshape(m, T * KM, T * KM)
            V = np.linalg.inv(np.eye(T * KM) + S)
            x = (A @ c[i].reshape(m, T, KM)).reshape(m, -1, 1)
            u = V @ x
            ll += 0.5 * float((u * x).sum() + np.linalg.slogdet(V)[1].sum())
            Q = (np.eye(T * KM) - V).reshape(m, T, KM, T, KM)
            k, u, flat = np.einsum("mtatb->ab", Q), u.reshape(-1, KM), Q.transpose(0, 1, 3, 2, 4).reshape(-1, KM * KM)
            know += k
            M += u.T @ u - k
            G += flat.T @ Q.transpose(0, 1, 3, 4, 2).reshape(-1, KM * KM)
        return ll, M, G, know
    return tell


def resize_careers(part, W, I, g, ratio=None, own=OWN):
    """(Next covariance, share of the prior's variance the data take away) for men who change: the most likely sizes given what the deliveries
    say of every year of every man. I and g, `across` for part.ix[part.n:], hold the other rows. But a man's splits, his side and his kind are
    not known for sure either, and part of what is said of his level may be theirs. Held, they took over from the level round by round: on
    made-up bowlers a level half as wide as the splits came out at a fifth of its size. So what is said of the years is scaled down, outcome by
    outcome as in `informed`, until they give way to it as far as they do with everything open (ratio: see `shares`)."""
    level, L = W[part.ix[part.n:]] + W[part.ix[part.man]], root(part.cov)
    if ratio is not None:
        scaled = lambda e: e[:, None] ** 0.5 * I * e ** 0.5
        share = lambda I: np.clip(np.diag(L @ by_career(part, I, g)(part.cov, L, None)[3] @ L) / np.diag(part.cov) / len(part.ix), 1e-9, 1 - 1e-6)
        alone = share(I)
        want, e = alone * ratio, np.ones(KM)
        for _ in range(12):
            have = share(scaled(e))
            e = np.clip(e * (want / (1 - want)) / (have / (1 - have)), 0.01, 5.0)
        I = scaled(e)
    V = np.linalg.inv(I)
    x, J = level + np.einsum("jab,jb->ja", V, g), 1.0 / np.einsum("jaa->ja", V)                 # every outcome by itself, the others unknown
    ll = np.empty((len(LV), KM))
    for k in range(KM):
        e, U, root_ = part.through(J[:, k])
        c = np.einsum("mts,mt->ms", U, root_ * part.laid(x[:, k])) ** 2
        t = np.exp(LV)[:, None] * e.ravel()
        ll[:, k] = 0.5 * ((t / (1.0 + t)) @ c.ravel() - np.log1p(t).sum(1))
    tell = by_career(part, I, g + np.einsum("jab,jb->ja", I, level))
    C = most_likely(np.diag(spreads(ll)), tell, own)
    L = root(C)
    return C, np.clip(np.diag(L @ tell(C, L, None)[3] @ L) / np.diag(C) / len(part.ix), 1e-6, 1.0)


def together(U, v, g, own):
    """Steps' covariance: variances v, and correlations from the fitted steps U, of which the data have settled the shares g. U must come from every
    outcome by itself: steps fitted with correlations show them whether they are there or not."""
    m = len(U)
    looks = m * np.sqrt(np.outer(g, g))                         # the steps are worth this many independent looks
    r = np.clip(U.T @ U / (m * np.sqrt(np.outer(v * g, v * g))), -1.0, 1.0) * looks / (looks + own)
    r[np.diag_indices(KM)] = 1.0
    w, Q = np.linalg.eigh(r)
    r = (Q * np.maximum(w, 0.02)) @ Q.T                         # a correlation the noise has taken too far
    z = np.sqrt(v / np.diag(r))
    return r * np.outer(z, z)


def damped(old, new, was=None, way=1.0):
    """Blocks that share a signal are all resized at once, so together they can go too far, and come back the next round, and so on for ever.
    So an outcome's spread goes half as far as before whenever it turns round, and a fifth further than before while it does not; `way` is how
    far the first round goes. Never further than `new` asks for: steps up to three times as long, tried to hurry the blocks that creep, did not
    come to rest on made-up walks, and the sizes they led to were the worse ones on held-out Tests. A spread that is next to nothing goes all the
    way: half the way in logs would be nothing again. Correlations always go half the way: those of rare outcomes jumped to and fro for nine
    rounds. Returns (covariance, (share of the way, move) for the next round)."""
    move = 0.5 * np.log(np.diag(new) / np.diag(old))
    share, before = was if was is not None else (np.full(KM, way), np.zeros(KM))
    share = np.where(move * before < 0, share / 2, np.minimum(1.2 * share, 1.0))
    share = np.where((np.diag(old) < LEAST ** 2) & (move > 0), 1.0, share)
    a, b = np.sqrt(np.diag(old)), np.sqrt(np.diag(new))
    z = b * np.exp((share - 1.0) * move)
    return 0.5 * (old / np.outer(a, a) + new / np.outer(b, b)) * np.outer(z, z), (share, move)


def weigh(q):
    """How much each row of a part counts in the part's averages."""
    return np.full(len(q.ix), 1 / len(q.ix)) if isinstance(q, Careers) else q.s[:, 0] / q.s.sum()


def gains(fitr, W, probes, seed, need=None, H=None):
    """For every part, the share of each outcome's prior variance that the data take away, averaged over its rows, its standard error, and the
    share if every other row were known, from random probes of the inverse curvature. Taking prior minus posterior inside each probe removes
    most of its noise: where the data say little the two are nearly equal. need: the parts whose share is wanted.

    H, what the data say of each row by itself, takes most of the noise that is left: with the other rows known the share can be worked out,
    and the same probes miss it by as much as they miss the one that is wanted (`alone`). An outcome with a small spread, tied to one with a
    large spread, needs that most: for the wickets of ODI bowlers it takes a standard error of 13% to 2%."""
    C, out, its, rng = Curvature(fitr, W), [[] for _ in fitr.parts], 0, np.random.default_rng(seed)
    sent = [[] for _ in fitr.parts]
    for i in range(probes):
        z, eps = np.zeros((fitr.p, KM)), []
        for q in fitr.parts:
            e = rng.choice((-1.0, 1.0), (len(q.ix), KM))
            eps.append(e)
            q.add(z, e * np.sqrt(q.s))
        x, k = C.solve(z, None, tol=0.02, most=250, need=need)
        its += k
        for q, e, o, b in zip(fitr.parts, eps, out, sent):
            o.append((e @ q.cov - np.sqrt(q.s) * q.of(x)) * e / np.diag(q.cov))
            b.append(e)
    res = []
    for i, (q, o, e) in enumerate(zip(fitr.parts, out, sent)):
        w, o, held = weigh(q), np.stack(o), None                # o: (probes, rows, outcomes)
        if H is not None and (need is None or need[i]):
            share, seen = q.alone(H, np.stack(e))
            held, o = w @ share, o - seen
        m = np.einsum("j,ijk->k", w, o) / probes
        se = np.sqrt(np.einsum("j,ijk->k", w ** 2, (o - m) ** 2)) / probes
        res.append((m if held is None else held + m, se, held))
    return res, its // probes


def shares(fitr, W, H, need, opened, probes, seed):
    """For every part, by outcome, the share of the prior's variance that the data take away with everything open, and its ratio to the share there
    would be if the other rows were known. The first is dear to work out, and to a few probes it is vague, but the ratio hardly moves while
    the sizes settle. So it is measured when there are probes (`gains`), joined to what was found before, and kept as measured in `opened`
    ({part: (ratio, its standard error)}); every other round works out the known share only. What goes for vague ratios: `left_open`."""
    held, its = {q.name: weigh(q) @ q.alone(H, np.zeros((0, len(q.ix), KM)))[0] for q, n in zip(fitr.parts, need) if n}, 0
    if probes:
        R, its = gains(fitr, W, probes, seed, need, H)
        for q, v, n in zip(fitr.parts, R, need):
            if n:
                r, se = v[0] / np.maximum(v[2], 1e-9), np.maximum(v[1] / np.maximum(v[2], 1e-9), 1e-6)
                if q.name in opened:
                    was, sw = np.array(opened[q.name][0]), np.array(opened[q.name][1])
                    a, b = 1.0 / (sw ** 2 + STALE ** 2), 1.0 / se ** 2
                    r, se = (a * was + b * r) / (a + b), (a + b) ** -0.5
                opened[q.name] = r.tolist(), se.tolist()
    ratio = [left_open(*map(np.array, opened[q.name])) if n else np.zeros(KM) for q, n in zip(fitr.parts, need)]
    return [(r * held[q.name] if n else r, r) for q, r, n in zip(fitr.parts, ratio, need)], its


# %% the loop
def table(fitr, new, R, fit, moves):
    """One line per part: rows, coefficients the data pin down, how far the spreads they pin down want to move, every outcome's spread, two
    correlations, and `fit_`: the fitted rows' mean square over what the old size makes of it (above one: too small)."""
    rows, at = [], NAMES.index
    for q, c, r, f, m in zip(fitr.parts, new, R, fit, moves):
        b, known = np.sqrt(np.diag(c)), np.maximum(r[0], 1e-9)
        rows.append(dict(part=q.name, rows=len(q.ix), pinned=float(r[0].sum()) * len(q.ix), moved=float(known @ np.abs(m) / known.sum()),
                         **{n: b[k] for k, n in enumerate(NAMES)},
                         r14=c[at("r1"), at("r4")] / (b[at("r1")] * b[at("r4")]), r46=c[at("r4"), at("r6")] / (b[at("r4")] * b[at("r6")]),
                         **{"fit_" + n: f[at(n)] for n in ("wide", "wicket", "r1", "r4", "r6")}))
    return pd.DataFrame(rows)


def size(X, y, w, D, lam, W=None, priors=None, rounds=8, probes=6, seed=0, say=print, keep=None, hold=(), still=0.02, way=1.0, opened=None):
    """Covariances for every part of a design but the overall level, the parts of a few rows and those named in `hold`, which stay as they
    are. Goes on until the spreads want to move by less than `still`, averaged over what the data pin down, and none is still growing, or for
    `rounds` rounds. Returns ({part: covariance}, the last fit's coefficients, the last round's table). `priors`: sizes to go on from; way: see
    `damped`. The probes are for the first round (`shares`); opened: a dict that keeps what they say, for another run to go on with."""
    was, opened = {}, {} if opened is None else opened
    for r in range(rounds):
        t = time.time()
        f = PriorFitter(X, y, w, D, lam, priors)
        res = f.solve(W)
        W, tf = f.W, time.time() - t
        need = np.array([len(q.ix) >= FEW and q.name not in hold for q in f.parts])
        rows = [q.ix[q.n:] if isinstance(q, Careers) else q.ix for q, n in zip(f.parts, need) if n and q.name.startswith("ridge_") and q.name[6:] not in {*SITUATION, *RANDOM}]
        rows, at = np.concatenate(rows) if rows else np.zeros(0, int), np.zeros(f.p, int)
        at[rows], (I, g), H = np.arange(len(rows)), across(f, W, rows), f.row_curves(W, prior=False)
        H[rows] = I * f.weight[rows][:, None, None]
        walks = resize_walks(f, W, hold)
        R, its = shares(f, W, H, need & np.array([q.name not in walks for q in f.parts]), opened, 0 if r else probes, seed)
        R = [(walks[q.name][1], None) if q.name in walks else v for q, v in zip(f.parts, R)]
        new, fit, moves = [], [], []
        for q, v, n in zip(f.parts, R, need):
            if n:
                if q.name in walks:
                    c = walks[q.name][0]
                    was[q.name] = 1.0, 0.5 * np.log(np.diag(c) / np.diag(q.cov))
                else:
                    i = at[q.ix[q.n:]] if isinstance(q, Careers) else None
                    c = resize(q, W, H, v[1]) if i is None else resize_careers(q, W, I[i], g[i], v[1])[0]
                    c, was[q.name] = damped(q.cov, c, was.get(q.name), way)
                u = (q.s * q.of(W) ** 2).sum(0) / (q.s[:, 0] @ q.room) / np.diag(q.cov) / np.maximum(v[0], 1e-9)
                m = was[q.name][1]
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
            say(f"round {r + 1}: fit {res.nit} steps {tf:.0f}s, {f'{probes} probes of {its} steps' if its else 'no probes'}, {time.time() - t:.0f}s in all; loss {res.fun:.0f}; "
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


def run(key, name, fold, rounds=8, probes=6, start=None, hold=False, way=None):
    """Size a lab variant on a fold's training deliveries. `start`: the sizes of an earlier run (its .json; the .pkl beside it is where the
    first fit starts); near the end the sizes of rare outcomes swing about it, so the first round then goes half of the way unless `way` says
    otherwise. hold: leave the swings' sizes as they are there."""
    from models.intl.backtest import folds, lab
    from models.intl.backtest.warm import warm_start
    from models.intl.config import FORMATS
    from models.intl.fit import build_design
    f, w, idx, hl, lam, W, blocks = lab.training(key, name, fold)
    opened = {}
    if start:
        near = Path(start).with_suffix(".pkl")
        start = json.loads(Path(start).read_text())
        if near.exists():
            d = pickle.loads(near.read_bytes())
            W, blocks, opened = d["W"], d["blocks"], d.get("opened", {})
    D, X = build_design(f, idx, FORMATS[key], lam)
    W0 = None if W is None else warm_start(W, blocks, D.blocks, D.p)[0]
    out = folds.BASE / f"priors_{key}_{name}_{fold}.json"

    hist = []

    def keep(priors, T, r, W):       # every round, so that a run that is stopped loses one round at most
        for p in (out, out.with_suffix(f".r{r + 1}.json")):
            p.write_text(json.dumps(priors))
        out.with_suffix(".pkl").write_bytes(pickle.dumps(dict(W=W, blocks=D.blocks, opened=opened)))     # where the next fit can start
        hist.append(T.assign(round=r + 1))
        pd.concat(hist).to_csv(out.with_suffix(".csv"), index=False)
    print(f"{key} {name}/{fold}: {len(f):,} deliveries, {D.p:,} rows", flush=True)
    y = f["y"].to_numpy().copy()
    del f                            # a gigabyte or two that the rounds do not need
    pri, W, T = size(X, y, w, D, lam, W0, start, rounds, probes, say=lambda s: print(f"{key} {name}/{fold} {s}", flush=True), keep=keep,
                     hold=["ridge_" + b for b in RANDOM] if hold else (), way=way or (0.5 if start else 1.0), opened=opened)
    return pri, W, T


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("key"), a.add_argument("variant"), a.add_argument("fold")
    a.add_argument("--rounds", type=int, default=8), a.add_argument("--probes", type=int, default=6), a.add_argument("--start")
    a.add_argument("--way", type=float), a.add_argument("--hold", action="store_true"), a.add_argument("--publish", action="store_true"), a.add_argument("--doubt", action="store_true")
    a = a.parse_args()
    if a.publish:
        print("wrote", publish(a.key, a.variant, a.fold))
    elif a.doubt:
        d = write_doubt(a.key, a.variant, a.fold)
        print(pd.DataFrame({**{k: np.sqrt(np.diag(c)) for k, c in d["doubt"].items()}, "share of the swings' lift": d["share"]}, NAMES).T.round(3).to_string())
    else:
        print(run(a.key, a.variant, a.fold, a.rounds, a.probes, a.start, a.hold, a.way)[2].round(3).to_string(index=False))
