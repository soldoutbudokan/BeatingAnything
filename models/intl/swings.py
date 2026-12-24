"""How far a day can differ from what the ball model says: the swings' sizes, by the likelihood of whole matches.

    python -m models.intl.swings test size4 y2015 --start FILE       (FILE: the sizes a run of models.intl.priors left)

A match, a side's batting in it, an innings, and every man's batting and bowling in an innings share a swing each, a draw from a normal with a
covariance across the outcomes (fit.RANDOM). The simulator draws them, so their sizes decide how far apart totals, hundreds and five-wicket
hauls come out, and how much a good start says about the rest of the day.

models/intl/priors.py sizes every prior of the fit at once, from each row's most likely value and its curvature. For grounds, years and careers
that is close enough. A swing rests on one innings: a man is out once or not at all, and may hit no six. There the likelihood is far from normal,
and wides, no-balls and sixes come out too wide. Here each match's swings are averaged out instead. What they may have been, given its deliveries,
is taken as the normal closest to it (a Gaussian variational approximation): rates are averaged over that normal, not read off at its centre. The
sizes are the ones that make the seen matches most likely, by Fisher scoring. Made-up matches with known swings give them back.

On held-out matches of 2015 to 2018 (log likelihood of a match) these sizes beat the fit's own by 0.26 in 184 Tests (z 5.2) and by 0.08 in 359
ODIs (z 4.5), in every year. A Test's last two innings swing further than its first two, runs and wickets more together: a kind of their own for
them (`late`) adds 0.08 (z 4.5), again in every year.

The rates have to be the ones that hold given the swings (PriorFitter.settle), and those lean on the swings' sizes. So the fit is made again with
the new sizes, and the swings are sized again.

Threes go with twos, and run-outs have no swing here: too few to say.

The rates come from the same matches, and that has a price: every man's rates have taken in a part of what his days had of luck, so his days look
more alike than they were. Swings pin down so little (a man's day two to four per cent of its prior) that a few per cent of the luck are
most of what they are sized by: with the fitted rates a made-up world gave them back a fifth too small, and smaller with every pass. How much is
lost is measured, not guessed (`refine`): a world is made up from the present sizes on the same fixtures, fitted in the same way, and its swings
weighed twice, with the rates it was made with and with the fitted ones. What the first says more than the second is added to what the real
matches say.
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

from models.intl.fit import RANDOM, predict_eta, random_labels
from models.intl.priors import FREE, KM, NAMES, REF, SITUATION

try:
    from threadpoolctl import threadpool_limits
except ImportError:                                # then OPENBLAS_NUM_THREADS=1 has to be set by hand
    from contextlib import nullcontext
    threadpool_limits = lambda *a, **k: nullcontext()

KINDS = ["wide", "noball", "byes", "wicket", "r1", "r23", "r4", "r6"]              # the outcomes that swing
K = len(KINDS)
OF = np.array([KINDS.index({"r2": "r23", "r3": "r23"}.get(n, n)) if n != "runout" else -1 for n in NAMES])     # the fit's outcome -> one of them
TOP = ("re_match", "re_fmatch", "re_side")                  # swings that several innings of a match share; the others stay inside one
OWN = 30.0                                     # units' worth of belief that a kind's spreads keep to its size and the outcomes' usual pattern
BEND = 0.35                                    # how far off that pattern a spread may be, in logs
TINY = 1e-3                                    # variance of what has no swing of its own: threes against twos, run-outs
# blocks a made-up world keeps as the fit has them: what the state of a match, playing at home, a man's record elsewhere and a class of cricket do
AS_FITTED = {*SITUATION, "ha", "own", "comp", "comp_spin", "comp_ph", "bat_dom", "bowl_dom", "bat_xf", "bowl_xf", "bat_tier", "bowl_tier", "bowl_new"}


def reduce(eta, y=None):
    """(n, 10) log-odds against a dot ball, and outcomes 0 to 9 or -1 for a dot -> the same for KINDS. A run-out counts as part of the dot ball."""
    base = np.logaddexp(0.0, eta[:, NAMES.index("runout")])
    out = np.stack([np.logaddexp.reduce(eta[:, OF == g], axis=1) for g in range(K)], 1) - base[:, None]
    return out if y is None else (out, np.where(y >= 0, OF[np.maximum(y, 0)], -1))


def widen(C):
    """(8, 8) -> the fit's (10, 10): threes swing with twos."""
    E = np.zeros((KM, K))
    E[np.flatnonzero(OF >= 0), OF[OF >= 0]] = 1.0
    alone = np.isin(NAMES, ("runout", "r2", "r3"))
    return E @ C @ E.T + np.diag(np.where(alone, TINY, 0.0))


def narrow(C):
    """The fit's (10, 10) -> (8, 8)."""
    keep = [NAMES.index({"r23": "r2"}.get(n, n)) for n in KINDS]
    return np.asarray(C, float)[np.ix_(keep, keep)]


# %% one delivery
@nb.njit(fastmath=True, cache=True)
def _rates(off, i, e, p):
    """p <- delivery i's chances at log-odds off[i] + e, the dot ball at zero. Returns the log of their sum before scaling."""
    m = 0.0
    for a in range(len(p)):
        p[a] = off[i, a] + e[a]
        m = max(m, p[a])
    s = np.exp(-m)
    for a in range(len(p)):
        p[a] = np.exp(p[a] - m)
        s += p[a]
    for a in range(len(p)):
        p[a] /= s
    return np.log(s) + m


@nb.njit(fastmath=True, cache=True)
def _swing(top, un, z, i, T, U, e):
    """e <- the sum of delivery i's swings: its units among the match's (T) and, where z is not zero, its innings' (U)."""
    for a in range(len(e)):
        s = 0.0
        for q in range(top.shape[1]):
            s += T[top[i, q], a]
        for q in range(un.shape[1]):
            if z[i, q] != 0.0:
                s += z[i, q] * U[un[i, q], a]
        e[a] = s


@nb.njit(fastmath=True, cache=True)
def _known(top, un, z, i, Vt, V, Y, Q):
    """Q <- how surely the sum of delivery i's swings is known (lower triangle): Vt, V, Y are the posterior covariances of the match's
    units, of its innings' units, and between the two."""
    k = len(Q)
    Q[:] = 0.0
    for q in range(un.shape[1]):
        if z[i, q] == 0.0:
            continue
        x = un[i, q] * k
        for r in range(un.shape[1]):
            v, zz = un[i, r] * k, z[i, q] * z[i, r]
            if zz != 0.0:
                for a in range(k):
                    for b in range(a + 1):
                        Q[a, b] += zz * V[x + a, v + b]
        for r in range(top.shape[1]):
            v = top[i, r] * k
            for a in range(k):
                for b in range(a + 1):
                    Q[a, b] += z[i, q] * (Y[v + a, x + b] + Y[v + b, x + a])
    for q in range(top.shape[1]):
        x = top[i, q] * k
        for r in range(top.shape[1]):
            v = top[i, r] * k
            for a in range(k):
                for b in range(a + 1):
                    Q[a, b] += Vt[x + a, v + b]


@nb.njit(fastmath=True, cache=True)
def _averaged(off, i, e, Q, p, r, E, pm, J):
    """Rates (pm) and curvature (J) of delivery i averaged over a normal for its swings, mean e and covariance Q (lower triangle). Returns the
    averaged log of the sum. One plus the sum of the outcomes' odds, S, has an exact mean and variance, sums of lognormals; log S is taken to
    second order around that mean, and pm and J are its first and second derivatives in e. The odds of a six vary a lot but are a sliver of
    S, so what is left out is of the third order in something small. (Averaging over a few points far out does not do: with a variance of
    0.8 it makes sixes a sixth too likely, and then the sizes come out too small.)"""
    k, m = len(e), 0.0
    for a in range(k):
        p[a] = off[i, a] + e[a] + 0.5 * Q[a, a]
        m = max(m, p[a])
    s = np.exp(-m)
    for a in range(k):
        p[a] = np.exp(p[a] - m)
        s += p[a]
    for a in range(k):
        p[a] /= s
        r[a] = 0.0
    for a in range(k):
        for b in range(a + 1):
            E[a, b] = E[b, a] = np.expm1(Q[a, b])
    v = 0.0
    for a in range(k):
        for b in range(k):
            r[a] += p[b] * E[a, b]
        v += p[a] * r[a]                             # variance of S over its mean squared
    for a in range(k):
        pm[a] = p[a] * (1.0 - r[a] + v)
        for b in range(k):
            J[a, b] = -p[a] * p[b] * (1.0 + E[a, b] - 2.0 * (r[a] + r[b]) + 3.0 * v)
        J[a, a] += pm[a]
    return np.log(s) + m - 0.5 * v


# %% one match
@nb.njit(fastmath=True, cache=True)
def _value(off, y, top, un, z, ist, i0, i1, ust, T, U, tk, tu, prec):
    """Minus the log of what the match's swings (T, U) have to be likely by: the deliveries, and the priors."""
    k, f = off.shape[1], 0.0
    p, e = np.zeros(k), np.zeros(k)
    for n in range(i0, i1):
        u = U[ust[n]:ust[n + 1]]
        for i in range(ist[n], ist[n + 1]):
            _swing(top, un, z, i, T, u, e)
            f += _rates(off, i, e, p)
            if y[i] >= 0:
                f -= off[i, y[i]] + e[y[i]]
        for j in range(len(u)):
            f += 0.5 * (u[j] @ prec[tu[ust[n] + j]] @ u[j])
    for j in range(len(T)):
        f += 0.5 * (T[j] @ prec[tk[j]] @ T[j])
    return f


@nb.njit(fastmath=True, cache=True)
def _blocks(off, y, top, un, z, ist, i0, i1, ust, T, U, tk, tu, prec, Vt, Vs, Vx, averaged, A, gt, B, D, g, seen):
    """Gradient and curvature of `_value` at (T, U), or averaged over the normal around them: A, gt for the match's units, D, g for each
    innings', B between. Returns the (averaged) deliveries' part of the value. seen: empty, or every delivery's averaged rates and what the
    averaging adds to its log-odds (nothing, when they are not averaged)."""
    k, G, Gt, f = off.shape[1], un.shape[1], top.shape[1], 0.0
    p, e, r_, pm = np.zeros(k), np.zeros(k), np.zeros(k), np.zeros(k)
    Q, E, J = np.zeros((k, k)), np.zeros((k, k)), np.zeros((k, k))
    A[:] = 0.0
    gt[:] = 0.0
    for j in range(len(T)):
        A[j * k:(j + 1) * k, j * k:(j + 1) * k] += prec[tk[j]]
        gt[j * k:(j + 1) * k] += prec[tk[j]] @ T[j]
    for n in range(i0, i1):
        q0, u = n - i0, U[ust[n]:ust[n + 1]]
        Dn, Bn, gn = D[q0], B[q0], g[q0]
        Dn[:] = 0.0
        Bn[:] = 0.0
        gn[:] = 0.0
        for i in range(ist[n], ist[n + 1]):
            _swing(top, un, z, i, T, u, e)
            if averaged:
                _known(top, un, z, i, Vt, Vs[q0], Vx[q0], Q)
                f += _averaged(off, i, e, Q, p, r_, E, pm, J)
                if len(seen):
                    dot = 1.0 - pm.sum()
                    for a in range(k):
                        seen[i, a], seen[i, k + a] = pm[a], np.log(pm[a] / dot) - off[i, a] - e[a]
            else:
                f += _rates(off, i, e, pm)
                for a in range(k):
                    for b in range(k):
                        J[a, b] = -pm[a] * pm[b]
                    J[a, a] += pm[a]
                    if len(seen):
                        seen[i, a], seen[i, k + a] = pm[a], 0.0
            if y[i] >= 0:
                f -= off[i, y[i]] + e[y[i]]
                pm[y[i]] -= 1.0                      # from here on: rates minus what came
            for q in range(G):
                if z[i, q] == 0.0:
                    continue
                x = un[i, q] * k
                for a in range(k):
                    gn[x + a] += z[i, q] * pm[a]
                for r in range(G):
                    v, zz = un[i, r] * k, z[i, q] * z[i, r]
                    if zz != 0.0:
                        for a in range(k):
                            for b in range(k):
                                Dn[x + a, v + b] += zz * J[a, b]
                for r in range(Gt):
                    v = top[i, r] * k
                    for a in range(k):
                        for b in range(k):
                            Bn[v + a, x + b] += z[i, q] * J[a, b]
            for q in range(Gt):
                x = top[i, q] * k
                for a in range(k):
                    gt[x + a] += pm[a]
                for r in range(Gt):
                    v = top[i, r] * k
                    for a in range(k):
                        for b in range(k):
                            A[x + a, v + b] += J[a, b]
        for j in range(len(u)):
            P = prec[tu[ust[n] + j]]
            Dn[j * k:(j + 1) * k, j * k:(j + 1) * k] += P
            gn[j * k:(j + 1) * k] += P @ u[j]
    return f


@nb.njit(cache=True)
def _sound(A):
    """Whether a matrix holds numbers one can work with (fastmath would take this test for granted)."""
    for a in A.ravel():
        if not (-1e12 < a < 1e12):
            return False
    return True


@nb.njit(fastmath=True, cache=True)
def _invert(A, out):
    """out <- the inverse of A. Returns whether it has one."""
    try:
        out[:] = np.linalg.inv(A).T
    except Exception:
        return False
    return True


@nb.njit(fastmath=True, cache=True)
def _solve(A, gt, B, D, g, W, Vt, Vs, Vx, sT, sU):
    """The Newton step (sT, sU), and the inverse of the whole curvature: Vt for the match's units, Vs for each innings', Vx between. Given the
    match's units the innings are independent, so it goes innings by innings. Returns (log determinant, the step's size; 1e300 if there is no
    inverse)."""
    S, r, ld = A.copy(), gt.copy(), 0.0
    for q in range(len(D)):
        ld += np.linalg.slogdet(D[q])[1]
        if not _invert(D[q], Vs[q]):
            return 0.0, 1e300
        W[q][:] = B[q] @ Vs[q]
        S -= W[q] @ B[q].T
        r -= W[q] @ g[q]
    ld += np.linalg.slogdet(S)[1]
    if not _invert(S, Vt):
        return 0.0, 1e300
    sT[:] = Vt @ r
    dec = (gt * sT).sum()
    for q in range(len(D)):
        sU[q][:] = Vs[q] @ g[q] - W[q].T @ sT
        dec += (g[q] * sU[q]).sum()
        X = Vt @ W[q]
        Vs[q] += W[q].T @ X
        Vx[q][:] = -X
    return ld, dec


@nb.njit(fastmath=True, cache=True)
def _move(T, U, T0, U0, i0, i1, ust, k, step, sT, sU):
    """(T, U) <- (T0, U0) minus `step` times the Newton step."""
    for j in range(len(T)):
        for a in range(k):
            T[j, a] = T0[j, a] - step * sT[j * k + a]
    for n in range(i0, i1):
        for j in range(ust[n], ust[n + 1]):
            for a in range(k):
                U[j, a] = U0[j - ust[i0], a] - step * sU[n - i0][(j - ust[n]) * k + a]


@nb.njit(fastmath=True, cache=True)
def _add_information(out, R, x, v, w):
    """out[x.., v..] += w / 2 times the Kronecker product of R with itself."""
    k = len(R)
    for a in range(k):
        for c in range(k):
            for b in range(k):
                e = 0.5 * w * R[a, b]
                for q in range(k):
                    out[x + a * k + c, v + b * k + q] += e * R[c, q]


@nb.njit(fastmath=True, cache=True)
def _far(T, U, i0, i1, ust, tk, tu, prec, ld, Vt, Vs):
    """How far the normal of a match lies from the priors: (the means' distance, the covariances' size, the priors' log determinant)."""
    k, far, size, lp = T.shape[1], 0.0, 0.0, 0.0
    for j in range(len(T)):
        P = prec[tk[j]]
        lp += ld[tk[j]]
        far += T[j] @ P @ T[j]
        size += (P * Vt[j * k:(j + 1) * k, j * k:(j + 1) * k]).sum()
    for n in range(i0, i1):
        for j in range(ust[n + 1] - ust[n]):
            P, u = prec[tu[ust[n] + j]], U[ust[n] + j]
            lp += ld[tu[ust[n] + j]]
            far += u @ P @ u
            size += (P * Vs[n - i0][j * k:(j + 1) * k, j * k:(j + 1) * k]).sum()
    return far, size, lp


@nb.njit(parallel=True, fastmath=True, cache=True)
def _passes(off, y, top, un, z, ist, mst, ust, tst, tt, tu, C, w, U, T, maxit, tol, rounds, want, chunks, seen, lost):
    """Every match once, with covariances C (kinds, k, k). U, T: where the search for the most likely swings starts; they come back at them.
    rounds: how often the normal is moved closer to the posterior. A short match with wide swings can throw it off the scale (one in 1,800
    ODIs came out 22,000 too likely, and the sizes with it): one whose value ends up far from the value at its most likely swings is taken
    there, and marked in `lost`. seen: see `_blocks`; filled in at the end. want: 1 for all that follows, 2 for the gradient alone. Returns (minus log likelihood
    by match, and if wanted, by kind: the gradient in units of the covariance's own root, the expected information, the share of the prior
    the data take away, summed)."""
    M, k, nt = len(mst) - 1, off.shape[1], len(C)
    nll, P, none = np.zeros(M), nt * k * k, np.zeros((0, 2 * k))
    grad, info, pinned = np.zeros((chunks, nt, k, k)), np.zeros((chunks, P, P) if want == 1 else (1, 1, 1)), np.zeros((chunks, nt, k))
    Li, prec, ld = np.zeros((nt, k, k)), np.zeros((nt, k, k)), np.zeros(nt)
    for t in range(nt):
        Li[t] = np.linalg.inv(np.linalg.cholesky(C[t]))
        prec[t] = Li[t].T @ Li[t]
        for a in range(k):
            ld[t] += 2 * np.log(Li[t, a, a])
    for ch in nb.prange(chunks):
        for m in range(ch, M, chunks):
            i0, i1, t0, t1 = mst[m], mst[m + 1], tst[m], tst[m + 1]
            ni, dT, Tm, tk, wm = i1 - i0, (t1 - t0) * k, T[t0:t1], tt[t0:t1], w[m]
            dims = [(ust[n + 1] - ust[n]) * k for n in range(i0, i1)]
            A, Vt, gt, sT = np.zeros((dT, dT)), np.zeros((dT, dT)), np.zeros(dT), np.zeros(dT)
            D, Vs = [np.zeros((d, d)) for d in dims], [np.zeros((d, d)) for d in dims]
            B, W, Vx = [np.zeros((dT, d)) for d in dims], [np.zeros((dT, d)) for d in dims], [np.zeros((dT, d)) for d in dims]
            g, sU = [np.zeros(d) for d in dims], [np.zeros(d) for d in dims]
            # the most likely swings, by Newton steps that are halved until they help
            f, ldH, lik = _value(off, y, top, un, z, ist, i0, i1, ust, Tm, U, tk, tu, prec), 0.0, 0.0
            for it in range(maxit + 1):
                lik = _blocks(off, y, top, un, z, ist, i0, i1, ust, Tm, U, tk, tu, prec, Vt, Vs, Vx, False, A, gt, B, D, g, none)
                ldH, dec = _solve(A, gt, B, D, g, W, Vt, Vs, Vx, sT, sU)
                if it == maxit or dec < tol:
                    break
                step, T0, U0, now = 1.0, Tm.copy(), U[ust[i0]:ust[i1]].copy(), f
                for _ in range(12):
                    _move(Tm, U, T0, U0, i0, i1, ust, k, step, sT, sU)
                    now = _value(off, y, top, un, z, ist, i0, i1, ust, Tm, U, tk, tu, prec)
                    if now <= f - 1e-4 * step * dec:
                        break
                    step *= 0.5
                f = now
            # the normal closest to the posterior: its mean where the averaged gradient is nothing, its precision the averaged curvature
            modeT, modeU, room, sound = Tm.copy(), U[ust[i0]:ust[i1]].copy(), dT + sum(dims), True
            far, size, lp = _far(Tm, U, i0, i1, ust, tk, tu, prec, ld, Vt, Vs)
            plain = lik + 0.5 * (far + ldH - lp)
            for it in range(rounds + 1 if rounds else 0):
                lik = _blocks(off, y, top, un, z, ist, i0, i1, ust, Tm, U, tk, tu, prec, Vt, Vs, Vx, True, A, gt, B, D, g, seen if it == rounds else none)
                sound = _sound(A) and min([_sound(d) for d in D])
                if it == rounds or not sound:
                    break
                ldH, dec = _solve(A, gt, B, D, g, W, Vt, Vs, Vx, sT, sU)
                sound = dec < 1e12
                if not sound:
                    break
                _move(Tm, U, Tm.copy(), U[ust[i0]:ust[i1]].copy(), i0, i1, ust, k, 1.0, sT, sU)
            # log likelihood: the deliveries on average, less how far the normal is from the priors
            nll[m] = plain
            if rounds:
                far, size, lp = _far(Tm, U, i0, i1, ust, tk, tu, prec, ld, Vt, Vs)
                nll[m] = lik + 0.5 * (far + ldH - lp) + 0.5 * (size - room)
                if not sound or abs(nll[m] - plain) > 1.0 + 0.01 * room:
                    Tm[:] = modeT
                    U[ust[i0]:ust[i1]] = modeU
                    _blocks(off, y, top, un, z, ist, i0, i1, ust, Tm, U, tk, tu, prec, Vt, Vs, Vx, False, A, gt, B, D, g, seen)
                    _solve(A, gt, B, D, g, W, Vt, Vs, Vx, sT, sU)
                    nll[m], lost[m] = plain, 1
            if want:
                for j in range(t1 - t0):
                    a = tk[j]
                    x = Li[a] @ Tm[j].copy()
                    for l in range(t1 - t0):
                        R = -(Li[a] @ Vt[j * k:(j + 1) * k, l * k:(l + 1) * k].copy() @ Li[tk[l]].T)
                        if j == l:
                            R += np.eye(k)
                            pinned[ch, a] += wm * np.diag(R)
                            grad[ch, a] += 0.5 * wm * (np.outer(x, x) - R)
                        if want == 1:
                            _add_information(info[ch], R, a * k * k, tk[l] * k * k, wm)
                for n in range(i0, i1):
                    V, Y, nu = Vs[n - i0], Vx[n - i0], ust[n + 1] - ust[n]
                    for j in range(nu):
                        a = tu[ust[n] + j]
                        x = Li[a] @ U[ust[n] + j].copy()
                        for l in range(nu):
                            b = tu[ust[n] + l]
                            R = -(Li[a] @ V[j * k:(j + 1) * k, l * k:(l + 1) * k].copy() @ Li[b].T)
                            if j == l:
                                R += np.eye(k)
                                pinned[ch, a] += wm * np.diag(R)
                                grad[ch, a] += 0.5 * wm * (np.outer(x, x) - R)
                            if want == 1:
                                _add_information(info[ch], R, a * k * k, b * k * k, wm)
                        for l in range(t1 - t0 if want == 1 else 0):
                            R = -(Li[tk[l]] @ Y[l * k:(l + 1) * k, j * k:(j + 1) * k].copy() @ Li[a].T)
                            _add_information(info[ch], R, tk[l] * k * k, a * k * k, wm)
                            _add_information(info[ch], R.T.copy(), a * k * k, tk[l] * k * k, wm)
            Tm[:] = modeT                            # the next pass starts from the most likely swings
            U[ust[i0]:ust[i1]] = modeU
    G_, I_, P_ = np.zeros((nt, k, k)), np.zeros((P, P) if want == 1 else (1, 1)), np.zeros((nt, k))
    for ch in range(chunks):
        G_ += grad[ch]
        P_ += pinned[ch]
        if want == 1:
            I_ += info[ch]
    return nll, G_, I_, P_


# %% all matches
class Matches:
    """Deliveries laid out match by match and innings by innings. off (n, K): log-odds without swings; y: outcome, 0 to K - 1, or -1 for a
    dot ball; match, inn: codes; units {block: which unit of its kind each delivery belongs to, '' for none, or a pair with how much of the
    unit's swing it gets}; w: a weight for every match."""

    def __init__(self, off, y, match, inn, units, w=None):
        match, inn = pd.factorize(np.asarray(match))[0], np.asarray(inn, int)
        o = np.lexsort((np.arange(len(y)), inn, match))
        self.order, self.off, self.y = o, np.ascontiguousarray(np.asarray(off, float)[o]), np.asarray(y, np.int64)[o]
        match, inn, n = match[o], inn[o], len(o)
        new_match = np.r_[True, match[1:] != match[:-1]]
        new_inn = new_match | np.r_[True, inn[1:] != inn[:-1]]
        self.ist = np.r_[np.flatnonzero(new_inn), n].astype(np.int64)
        of_match, of_inn = np.cumsum(new_match) - 1, np.cumsum(new_inn) - 1
        self.first = o[new_match]                    # a delivery of every match, in the order given
        self.mst = np.r_[np.flatnonzero(new_match[self.ist[:-1]]), len(self.ist) - 1].astype(np.int64)
        self.w = np.ones(len(self.first)) if w is None else np.asarray(w, float)[self.first]
        self.kinds = [b for b in units if b in TOP] + [b for b in units if b not in TOP]
        nt = sum(b in TOP for b in units)
        load = [np.asarray(units[b][1], float)[o] if isinstance(units[b], tuple) else np.ones(n) for b in self.kinds]
        code = [pd.factorize(pd.Series(np.asarray(units[b][0] if isinstance(units[b], tuple) else units[b])[o]).replace("", np.nan))[0]
                for b in self.kinds]
        self.top, self.tt, self.tst = self._units(code[:nt], of_match, 0)
        self.un, self.tu, self.ust = self._units(code[nt:], of_inn, nt)
        self.z = np.stack([np.where(c >= 0, l, 0.0) for c, l in zip(code[nt:], load[nt:])], 1)
        self.U, self.T = np.zeros((len(self.tu), K)), np.zeros((len(self.tt), K))
        each = lambda kind, start, wt: np.bincount(kind, np.repeat(wt, np.diff(start)), len(self.kinds))
        self.n = each(self.tt, self.tst, self.w) + each(self.tu, self.ust, np.repeat(self.w, np.diff(self.mst)))      # weighted units of a kind

    @staticmethod
    def _units(codes, of, first):
        """Codes of each kind -> (n, kinds) numbers within the match or innings (`of`), the kind of every unit, and where each `of` starts."""
        N, out, count, found = of[-1] + 1, np.zeros((len(of), len(codes)), np.int64), np.zeros(of[-1] + 1, np.int64), []
        for t, c in enumerate(codes):
            ok = c >= 0
            u, at, back = np.unique(c[ok], return_index=True, return_inverse=True)
            g = of[ok][at]                           # the match or innings a unit belongs to
            assert (of[ok] == g[back]).all(), "a unit lies in two of them"
            k = np.lexsort((at, g))
            place = np.empty(len(u), np.int64)
            place[k] = np.arange(len(u)) - np.searchsorted(g[k], g[k])
            place += count[g]
            out[ok, t] = place[back]
            count += np.bincount(g, minlength=N)
            found.append((g, place, t))
        start = np.r_[0, np.cumsum(count)].astype(np.int64)
        kind = np.zeros(start[-1], np.int64)
        for g, place, t in found:
            kind[start[g] + place] = first + t
        return out, kind, start

    def run(self, C, want=False, maxit=25, tol=1e-4, rounds=3):
        """Minus the log likelihood of every match with swings of sizes C {block: (8, 8)}, and with `want` what `_passes` says of the sizes (2: the
        gradient alone)."""
        return self._run(C, want, maxit, tol, rounds, np.zeros((0, 2 * K)))

    def _run(self, C, want, maxit, tol, rounds, seen):
        A, self.lost = np.stack([C[b] + 1e-8 * np.eye(K) for b in self.kinds]), np.zeros(len(self.w), np.int64)
        with threadpool_limits(1, "blas"):                      # every thread has matches of its own: with threads inside threads it takes 40 times as long
            return _passes(self.off, self.y, self.top, self.un, self.z, self.ist, self.mst, self.ust, self.tst, self.tt, self.tu, A, self.w,
                           self.U, self.T, maxit, tol, rounds, int(want), 24, seen, self.lost)

    def averaged(self, C, maxit=25, tol=1e-4, rounds=3):
        """Every delivery, in the order given: (its rates averaged over what the swings of its match may have been, given all of it; what the
        averaging adds to its log-odds, against a dot ball, at the swings' mean)."""
        seen, out = np.zeros((len(self.y), 2 * K)), np.empty((len(self.y), 2 * K))
        self._run(C, False, maxit, tol, rounds, seen)
        out[self.order] = seen
        return out[:, :K], out[:, K:]


# %% sizes
_pairs = [(a, b) for a in range(K) for b in range(a, K)]
_sym = np.zeros((K * K, len(_pairs)))                # symmetric matrices, by their free entries
for _q, (_a, _b) in enumerate(_pairs):
    _sym[_a * K + _b, _q] = _sym[_b * K + _a, _q] = 1.0 if _a == _b else np.sqrt(0.5)


def _log(C):
    v, U = np.linalg.eigh(C)
    return (U * np.log(np.maximum(v, 1e-7))) @ U.T


def _exp(A):
    v, U = np.linalg.eigh(0.5 * (A + A.T))
    return (U * np.exp(np.clip(v, -16, 3))) @ U.T


def usual(C, pinned, n):
    """What the sizes are believed to be before the data. An outcome's variance in a kind of swing is the kind's times the outcome's (sixes vary
    more than singles in all of them), give or take BEND in logs of the spread, and outcomes go together as in all kinds taken together. pinned:
    how many units' worth the data say of each spread; n: units."""
    kinds = list(C)
    v = np.stack([np.log(np.diag(C[b])) for b in kinds])
    said, bend, loose = pinned ** 2 / (2 * n[:, None]), 1 / (2 * BEND) ** 2, 1 / 2 ** 2
    w, a, b = said * bend / (said + bend), np.zeros(len(kinds)), np.zeros(K)
    for _ in range(50):
        a = (w * (v - b)).sum(1) / w.sum(1)
        b = (w * (v - a[:, None])).sum(0) / (w.sum(0) + loose)
    v = (said * v + bend * (a[:, None] + b)) / (said + bend)
    R = np.zeros((K, K))
    for t, x in enumerate(kinds):
        s = np.sqrt(np.diag(C[x]))
        R += pinned[t].mean() * C[x] / np.outer(s, s)
    R = 0.8 * R / pinned.mean(1).sum() + 0.2 * np.eye(K)
    return {x: R * np.outer(np.exp(0.5 * v[t]), np.exp(0.5 * v[t])) for t, x in enumerate(kinds)}


def step(D, C, own=OWN, twin=()):
    """One step of Fisher scoring for the sizes. twin: the matches of a made-up world, with the rates it was made with and with rates fitted to
    them (`refine`); what the first pair say more than the second is what fitting takes away, and is given back. Returns (minus log likelihood,
    the same with the belief, the next sizes)."""
    nll, g, I, pinned = D.run(C, True)
    f = float(D.w @ nll)
    for M, sign in zip(twin, (1.0, -1.0)):
        nll, more = M.run(C, 2)[:2]
        f += sign * float(M.w @ nll)
        g += sign * more
    penalised = f
    before = usual({b: C[b] for b in D.kinds}, pinned, D.n)
    roots = {b: np.linalg.cholesky(C[b] + 1e-8 * np.eye(K)) for b in D.kinds}
    for t, b in enumerate(D.kinds):
        Li = np.linalg.inv(roots[b])
        Z, q = Li @ before[b] @ Li.T, slice(t * K * K, (t + 1) * K * K)
        g[t] += 0.5 * own * (Z - np.eye(K))
        I[q, q] += 0.5 * own * np.eye(K * K)
        penalised += 0.5 * own * (np.trace(Z) - np.linalg.slogdet(Z)[1] - K)      # none at the belief itself, which moves with the sizes
    S = np.kron(np.eye(len(D.kinds)), _sym)
    H = S.T @ I @ S
    X = (S @ np.linalg.solve(H + 1e-6 * np.trace(H) / len(H) * np.eye(len(H)), S.T @ g.ravel())).reshape(-1, K, K)
    out = {}
    for t, b in enumerate(D.kinds):
        v, V = np.linalg.eigh(X[t])
        out[b] = roots[b] @ (V * np.exp(np.clip(v, -1.4, 1.4))) @ V.T @ roots[b].T
    return f, penalised, out


def size(D, C, rounds=10, own=OWN, enough=0.5, say=print, twin=()):
    """The most likely sizes, from C on. A step that makes things worse is taken back half the way. twin: see `step`. Returns (sizes, minus log
    likelihood)."""
    C, pace = {b: np.asarray(C[b], float) for b in D.kinds}, 1.0
    best = (np.inf, C, np.inf)
    for r in range(rounds):
        f, penalised, new = step(D, C, own, twin)
        say(f"   swings, round {r + 1}: minus log likelihood {f:.2f}" + (f", {D.lost.sum()} matches off the scale" if D.lost.sum() else ""))
        if penalised > best[0] + 1.0:
            C, pace = {b: _exp(0.5 * (_log(C[b]) + _log(best[1][b]))) for b in C}, 0.6
            continue
        gain = best[0] - penalised
        if gain > 0:
            best = (penalised, C, f)
        if gain < enough and r > 2:
            break
        C = {b: _exp(_log(C[b]) + pace * (_log(new[b]) - _log(C[b]))) for b in C}
    return best[1], best[2]


def layout(f, eta, w, blocks, lam):
    """`Matches` of a fit's deliveries f. eta: its log-odds of the ten outcomes without any swing; blocks: the swings it has."""
    y = np.full(KM + 1, -1)
    y[FREE] = np.arange(KM)
    off, out = reduce(eta, y[f["y"].to_numpy()])
    return Matches(off, out, f["match_id"].astype(str), f["inn"], {b: random_labels(f, b, lam).to_numpy() for b in blocks}, w)


def of_fit(fitr, f, at=None):
    """`Matches` of a settled fit (priors.PriorFitter): its deliveries f, or those numbered `at`, with the rates that hold given the swings."""
    blocks, W = [b for b in RANDOM if b in fitr.D.blocks], fitr.given.copy()
    W[fitr.rows(RANDOM)] = 0.0
    if at is None:
        return layout(f, predict_eta(fitr.X, W), fitr.w, blocks, fitr.lam)
    return layout(f.iloc[at], predict_eta(fitr.X[at], W), fitr.w[at], blocks, fitr.lam)


def share(fitr, f, sample=150, seed=0):
    """How much of what PriorFitter.settle adds for the swings holds, by outcome, for a settled fit and its deliveries f. `settle` takes each
    swing to be as well known as its own deliveries make it if nothing else about the match had to be found out from them. But a match, its
    innings and stages and the men in it share the same deliveries: more of one means less of another, and their sum is known better than
    the parts. Whole matches say what the averaging adds in truth. Taken from `sample` matches, drawn by their weight."""
    code = pd.factorize(f["match_id"].astype(str))[0]
    w = fitr.w[np.unique(code, return_index=True)[1]]
    some = np.random.default_rng(seed).choice(len(w), min(sample, len(w)), replace=False, p=w / w.sum())
    at, on = np.flatnonzero(np.isin(code, some)), OF >= 0
    rates, adds = of_fit(fitr, f, at).averaged({b: narrow(q.cov) for q in fitr.parts for b in [q.name[6:]] if q.name.startswith("ridge_") and b in RANDOM})
    own = fitr.lifts(fitr.given, fitr.lifted, at)[:, [int(np.flatnonzero(OF == g)[0]) for g in range(K)]]
    out = np.ones(KM)
    out[on] = ((rates * adds).sum(0) / (rates * own).sum(0))[OF[on]]
    return out


# %% the sizing run
# where a kind that the file has no size for begins: another kind's covariance and how much of it
BEGIN = {"re_fmatch": ("re_match", 0.6), "re_finn": ("re_inn", 0.8), "re_late": ("re_inn", 1.0), "re_stage": ("re_inn", 0.6), "re_lstage": ("re_inn", 0.6), "re_short": ("re_inn", 0.6), "re_spell": ("re_bowl", 0.5)}


def started(pri, blocks):
    """Sizes to start from for a design with kinds of swings the file knows nothing of. An innings' own swing gives way to its stages."""
    new = {b: pri["ridge_" + at] for b, (at, _) in BEGIN.items() if b in blocks and "ridge_" + b not in pri}
    out = {**pri, **{"ridge_" + b: (BEGIN[b][1] * np.asarray(c, float)).tolist() for b, c in new.items()}}
    if "re_stage" in new:
        out.update({"ridge_" + b: (0.3 * np.asarray(out["ridge_" + b], float)).tolist() for b in ("re_inn", "re_late") if b in blocks})
    return out


def settled(fitr, f, W):
    """The fit, from W on, with the rates that hold given the swings and the share of their lift that holds."""
    fitr.solve(W, 400, 1e-8)
    fitr.given = fitr.settle(fitr.W)
    fitr.share = share(fitr, f)
    fitr.given = fitr.settle(fitr.given)
    return fitr


def made_up(fitr, seed=0):
    """(Outcomes, coefficients) of a world like the one a settled fit describes: men, sides, grounds, years and swings drawn from their priors, all
    else as fitted, and every outcome as often as among the deliveries."""
    rng, W, w = np.random.default_rng(seed), fitr.given.copy(), fitr.w / fitr.w.sum()
    for q in fitr.parts:
        if q.name.partition("_")[2] not in AS_FITTED:
            q.draw(rng, W)
    want, level = np.array([w @ (fitr.y == k) for k in FREE]), fitr.D.blocks["level"][0]
    for _ in range(8):
        have = w @ fitr.probs(W)
        W[level] += np.log(want / have) - np.log((1.0 - want.sum()) / (1.0 - have.sum()))
    c, u = fitr.probs(W).cumsum(1), rng.random(fitr.n)
    return np.where(c[:, -1] > u, np.array(FREE)[(c > u[:, None]).argmax(1)], REF).astype(fitr.y.dtype), W


def refine(make, f, pri, W, rounds=4, times=3, say=print, keep=None, seed=0):
    """The swings' sizes by whole matches, `times` over: fit and settle, make up a world with the present sizes and fit that, size the swings by the
    real matches and what fitting took away in the made-up ones. make(y, pri): a fitter for outcomes y with sizes pri; f: the deliveries; W: where
    the first fit starts; keep(pri, W): called after every pass. Returns (all the sizes, coefficients)."""
    for i in range(times):
        fitr = settled(make(f["y"].to_numpy(), pri), f, W)
        W, real, D, X, w, lam = fitr.W, of_fit(fitr, f), fitr.D, fitr.X, fitr.w, fitr.lam
        y, true = made_up(fitr, seed + i)
        del fitr
        say(f"pass {i + 1}: fitted and settled")
        g = f.assign(y=y)
        fitr = settled(make(y, pri), g, true)
        base = true.copy()
        base[fitr.rows(RANDOM)] = 0.0
        twin = layout(g, predict_eta(X, base), w, [b for b in RANDOM if b in D.blocks], lam), of_fit(fitr, g)
        del fitr, g, true, base
        say(f"pass {i + 1}: and a made-up world")
        C, _ = size(real, {b: narrow(pri["ridge_" + b]) for b in real.kinds}, rounds, say=say, twin=twin)
        pri = {**pri, **{"ridge_" + b: np.round(widen(c), 8).tolist() for b, c in C.items()}}
        say(show(C))
        if keep:
            keep(pri, W)
    return pri, W


def run(key, name, fold, start, rounds=4, times=3, say=print):
    """Sizes the swings of a lab variant on a fold's training deliveries (`refine`), from the sizes in the file `start` on. Writes all the sizes,
    the new ones of the swings among them, to priors_<key>_<name>_<fold>.json."""
    from models.intl.backtest import folds, lab
    from models.intl.backtest.warm import warm_start
    from models.intl.config import FORMATS
    from models.intl.fit import build_design
    from models.intl.priors import PriorFitter
    f, w, idx, hl, lam, _, _ = lab.training(key, name, fold)
    start, t = Path(start), time.time()
    pri, d = json.loads(start.read_text()), pickle.loads(start.with_suffix(".pkl").read_bytes())
    D, X = build_design(f, idx, FORMATS[key], lam)
    out = folds.BASE / f"priors_{key}_{name}_{fold}.json"

    def keep(pri, W):
        out.write_text(json.dumps(pri))
        out.with_suffix(".pkl").write_bytes(pickle.dumps(dict(W=W, blocks=D.blocks)))
    return refine(lambda y, pri: PriorFitter(X, y, w, D, lam, pri), f, started(pri, D.blocks), warm_start(d["W"], d["blocks"], D.blocks, D.p)[0], rounds, times,
                  lambda s: say(f"{key} {name}/{fold} {time.time() - t:5.0f}s" + ("\n" if "\n" in s else " ") + s), keep)[0]


def show(C):
    """A line per kind: its spreads, and how wickets go with runs."""
    at, rows = KINDS.index("wicket"), []
    for b, c in C.items():
        s = np.sqrt(np.diag(c))
        rows.append({"swing": b, **dict(zip(KINDS, s)), **{f"wicket~{n}": c[at, i] / (s[at] * s[i]) for i, n in enumerate(KINDS) if n in ("r1", "r4", "r6")}})
    return pd.DataFrame(rows).round(3).to_string(index=False)


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("key"), a.add_argument("variant"), a.add_argument("fold"), a.add_argument("--start", required=True)
    a.add_argument("--rounds", type=int, default=4), a.add_argument("--times", type=int, default=3)
    a = a.parse_args()
    run(a.key, a.variant, a.fold, a.start, a.rounds, a.times)
