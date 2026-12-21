"""Score walk-forward backtest forecasts of Tests against market prices: accuracy, information, betting, power.

    python -m models.intl.market.score VARIANT[:SIM] [VARIANT[:SIM] ...] [--prices PATH] [--out DIR] [--boot N]
                                       [--sources kalshi,polymarket,...]

An entry is a backtest variant and simulation name as in `python -m models.intl.backtest report` (":SIM" left out
means "base"). Only matches every entry simulated are scored. Tables are printed and written as csv (plus
meta.json) to data/processed/intl/market_score/<entries>/ unless --out is given.

Design (declared in reports/cricket-test-market-scoring-2026-12-11.md before the scored run):
  information   h24 prices (24 hours before the scheduled start) are compared with the pre-toss forecast p_*.
                Close prices (at the scheduled start, after the toss) with the toss-known forecast q_* when the
                price saw the toss: Kalshi, Pinnacle and Betfair record every change, so a quote standing at the
                start has; a Polymarket bucket has only if it ends within TOSS_MIN minutes of the start. Older
                Polymarket closes are compared with p_* and are not bet at the close.
  structure     three-way books (three_binary): three-way scores against the model's (pA, pB, pD) and two-way
                scores against pA / (pA + pB). Two sides, no draw (Pinnacle, Betfair, the Kambi books) and draw
                no bet (DraftKings, ...): two-way only, decided matches. Draw settles half (two_way_half, some
                Kalshi and one Polymarket): the price of P(A) + P(draw) / 2, scored against the outcome 1, 0 or 1/2
                with the same log loss and Brier formula.
  consensus     per match and state: two-way = median of the usable two-way prices, draw = median of the
                three-way books' draw prices, three-way = ((1 - d) t, (1 - d)(1 - t), d). At the close only
                sources that saw the toss are used when there is one. Bookmakers that copy one odds feed
                (prices.FEEDS) count once: the feed's median goes into the median across feeds. Declared on
                20 December 2026, before any score against the other bookmakers was computed.
  Elo           the harness's results-only Elo (elo_A), two-way only, the same at both states.
  stacking      logistic regression without intercept on log-odds, decided matches, two-way consensus; scored
                leave one match out (the priced matches fall in four folds, one of them with a single match).
  betting       one bet per match and state: the payoff (A, B, draw, A or B with a draw paying half) with the
                largest edge = model P(payoff) - cost-inclusive price, at the cheapest venue for that payoff, if
                the edge exceeds the threshold (EDGES; PRIMARY_EDGE is the headline). Flat one-unit stakes and
                quarter Kelly capped at 5% of the bankroll. Costs: Kalshi ask = mid + spread / 2 plus the taker fee
                0.07 p (1 - p); Polymarket mid + POLY_HALF_SPREAD; a bookmaker 1 / odds; Betfair back price with 5%
                commission on net winnings. A draw-no-bet bet bought at c pays 1 on its side and c (the stake) on a
                draw. Stake limits and account restrictions at bookmakers are not modelled.
  closing line  for bets at the h24 price: CLV = (value of the payoff at the closing consensus) / price paid - 1,
                and move = closing fair value - h24 fair value (positive: the close moved toward the model).
                Movement test on every match: slope of the consensus's move in two-way log-odds on the model's
                h24 gap to it.
  intervals     95% bootstrap over matches (paired where two forecasters are compared), N_BOOT resamples; none
                on fewer than MIN_BOOT observations.
"""
# %% imports
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar
from scipy.stats import chi2, norm

from models.intl.backtest import scoring
from models.intl.config import ROOT
from models.intl.market.collect import ODDSPAPI_BOOK_GROUPS
from models.intl.market.prices import BETFAIR_COMMISSION, FEEDS, KALSHI_FEE, POLY_HALF_SPREAD, load_prices

OUT = ROOT / "data" / "processed" / "intl" / "market_score"
STATES = ("h24", "close")
TOSS_MIN = 30                                  # the toss is about 30 minutes before the scheduled start
FRESH_BOOKS = ("kalshi", "pinnacle", "betfair")  # record every change: the quote at the start has seen the toss
BOOKMAKERS = {"pinnacle", *(b for g in ODDSPAPI_BOOK_GROUPS for b in g)}   # the margin is in the odds: cost 1 / odds
EDGES = (0.0, 0.03, 0.06)
PRIMARY_EDGE = 0.03
KELLY_FRACTION, KELLY_CAP = 0.25, 0.05
N_BOOT = 10000
MAX_PRICE = 0.99
MIN_BOOT = 10                                  # no interval on fewer observations than this
PAYOFF = {"A": (1, 0, 0), "B": (0, 1, 0), "draw": (0, 0, 1), "A_half": (1, 0, 0.5), "B_half": (0, 1, 0.5)}
OFFERS = {"three_binary": (("A", "rA"), ("B", "rB"), ("draw", "rD")), "two_sides_no_draw": (("A", "rA"), ("B", "rB")),
          "two_way_half": (("A_half", "rA"), ("B_half", "rB")), "draw_no_bet": (("A_dnb", "rA"), ("B_dnb", "rB"))}
Z80 = norm.ppf(0.975) + norm.ppf(0.8)          # two-sided 5% test with 80% power


# %% intervals


def boot_mean(d, n=N_BOOT, seed=0):
    """(mean, lo, hi) of d with a 95% bootstrap interval over its elements (none under MIN_BOOT of them)."""
    d = np.asarray(d, float)
    if len(d) < MIN_BOOT:
        return (float(d.mean()) if len(d) else np.nan, np.nan, np.nan)
    b = d[np.random.default_rng(seed).integers(0, len(d), (n, len(d)))].mean(1)
    return float(d.mean()), *map(float, np.percentile(b, [2.5, 97.5]))


def boot_ratio(num, den, n=N_BOOT, seed=0):
    """(sum num / sum den, lo, hi), elements resampled together."""
    num, den = np.asarray(num, float), np.asarray(den, float)
    if len(num) < MIN_BOOT or den.sum() <= 0:
        return (float(num.sum() / den.sum()) if len(num) and den.sum() > 0 else np.nan, np.nan, np.nan)
    i = np.random.default_rng(seed).integers(0, len(num), (n, len(num)))
    b = num[i].sum(1) / np.maximum(den[i].sum(1), 1e-12)
    return float(num.sum() / den.sum()), *map(float, np.percentile(b, [2.5, 97.5]))


def fmt(m, lo, hi, d=3):
    return "" if np.isnan(m) else f"{m:+.{d}f} [{lo:+.{d}f}, {hi:+.{d}f}]" if not np.isnan(lo) else f"{m:+.{d}f}"


# %% prices oriented to side A, and the consensus


def orient(prices, matches):
    """Market rows (load_prices(state=None) format) for the backtest matches, turned to the harness's side A.
    Fair: pA, pB, pD, two (P(A | decided)), half (P(A) + P(draw) / 2); raw leg prices rA, rB, rD; toss: the price
    saw the toss (see the module docstring)."""
    m = prices.merge(matches[["match_id", "A", "B"]], on="match_id", how="inner")
    ok = ((m["team1"] == m["A"]) & (m["team2"] == m["B"])) | ((m["team1"] == m["B"]) & (m["team2"] == m["A"]))
    if not ok.all():
        raise ValueError(f"market sides do not match the backtest's: {m.loc[~ok, 'match_id'].tolist()}")
    f = (m["team1"] == m["B"]).to_numpy()
    sw = lambda a, b: (np.where(f, m[b], m[a]).astype(float), np.where(f, m[a], m[b]).astype(float))
    pA, pB = sw("p_team1", "p_team2")
    rA, rB = sw("raw_team1", "raw_team2")
    flip = lambda c: np.where(f, 1 - m[c], m[c]).astype(float)
    close = m["state"].eq("close")
    toss = close & (m["source"].isin(FRESH_BOOKS) | (m["age_min"] <= TOSS_MIN))
    return pd.DataFrame(dict(match_id=m["match_id"].astype(str), state=m["state"], source=m["source"], structure=m["structure"],
                             pA=pA, pB=pB, pD=m["p_draw"].astype(float), two=flip("p_team1_two_way"), half=flip("p_team1_half"),
                             rA=rA, rB=rB, rD=m["raw_draw"].astype(float), spread=m["spread"].astype(float),
                             age_min=m["age_min"].astype(float), toss=toss.to_numpy(),
                             feed=m["source"].map(lambda x: FEEDS.get(x, x)).to_numpy()))


def usable(g):
    """The rows of one match and state that a consensus or closing value is built from: at the close, the ones
    that saw the toss when there is one."""
    return g[g["toss"]] if g["toss"].any() else g


def consensus(o):
    """One row per match and state, source 'consensus' (see the module docstring)."""
    rows = []
    for (mid, st), g in o.groupby(["match_id", "state"], sort=False):
        g = usable(g)
        f = g.groupby("feed")[["two", "pD", "half"]].median()   # one voice per odds feed
        t, d = f["two"].median(), f["pD"].median()
        rows.append(dict(match_id=mid, state=st, source="consensus", structure="consensus", pA=(1 - d) * t, pB=(1 - d) * (1 - t),
                         pD=d, two=t, half=f["half"].median(), toss=bool(g["toss"].any()), sources="+".join(sorted(g["source"])),
                         feeds=len(f)))
    return pd.DataFrame(rows)


def payoff(k, c=np.nan):
    """What one contract of payoff k bought at c pays on (A, B, draw). Draw no bet returns the stake on a draw."""
    return np.array({"A_dnb": (1, 0, c), "B_dnb": (0, 1, c)}.get(k) or PAYOFF[k], float)


def fair_value(g, pay, c=np.nan):
    """Margin-free value of payoff `pay` (bought at c, which only draw no bet uses): the median over odds feeds of
    each feed's median over its rows that can value it."""
    w = payoff(pay, c)
    feed = g["feed"] if "feed" in g else pd.Series(np.arange(len(g)), index=g.index)
    three = g["pD"].notna()
    v = (g["pA"] * w[0] + g["pB"] * w[1] + g["pD"] * w[2]).where(three)
    if pay.endswith("_half"):
        h = g["half"].where(g["structure"] == "two_way_half")
        v = v.fillna(h if pay == "A_half" else 1 - h)
    v = v.dropna()
    return float(v.groupby(feed.loc[v.index]).median().median()) if len(v) else np.nan


# %% forecasts


def load_forecasts(entries, base=None):
    """One row per match every entry simulated: facts, <entry>|p_A ... <entry>|q_draw, and Elo's elo_A."""
    from models.intl.backtest import elo as elo_mod, report, simulate
    F = None
    for e in entries:
        v, s = report.parse(e)
        x = simulate.load_sims(v, s, None, base)
        x["match_id"] = x["match_id"].astype(str)
        k = {f"{a}_{b}": f"{e}|{a}_{b}" for a in "pq" for b in ("A", "B", "draw")}
        x = x.rename(columns=k)
        F = x[["match_id", "date", "A", "B", "res", "fold", *k.values()]] if F is None else F.merge(x[["match_id", *k.values()]], on="match_id")
    el = elo_mod.load()
    el["match_id"] = el["match_id"].astype(str)
    F = F.merge(el[["match_id", "elo_A"]], on="match_id", how="left")
    if F["elo_A"].isna().any():
        raise RuntimeError("a held-out match has no Elo forecast")
    return F.sort_values("date").reset_index(drop=True)


def probs(x, e, toss):
    """(pA, pB, pD) of entry e: toss-known where toss is true, pre-toss elsewhere."""
    t = np.asarray(toss, bool)
    return tuple(np.where(t, x[f"{e}|q_{k}"], x[f"{e}|p_{k}"]).astype(float) for k in ("A", "B", "draw"))


def outcome(res, kind):
    res = np.asarray(res)
    return (res == "A").astype(float) if kind == "two" else np.where(res == "A", 1.0, np.where(res == "B", 0.0, 0.5))


def losses(kind, p, res):
    """Per-match (log loss, Brier) for a two-way, half or three-way forecast."""
    if kind == "three":
        pa, pb, pd_ = (np.asarray(v, float) for v in p)
        res = np.asarray(res)
        o = np.column_stack([res == "A", res == "B", (res != "A") & (res != "B")]).astype(float)
        return scoring.ll3_each(pa, pb, pd_, res), ((np.column_stack([pa, pb, pd_]) - o) ** 2).sum(1)
    y, p = outcome(res, kind), np.asarray(p, float)
    return scoring.ll2_each(p, y), (p - y) ** 2


def forecasters(x, entries):
    """name -> {kind: forecast} on the rows of x (a market frame joined to the forecasts)."""
    out = {"market": {"two": x["two"].to_numpy(float), "three": (x["pA"].to_numpy(float), x["pB"].to_numpy(float), x["pD"].to_numpy(float)),
                      "half": x["half"].to_numpy(float)}}
    for e in entries:
        pa, pb, pd_ = probs(x, e, x["toss"])
        out[e] = {"two": scoring.two_way(pa, pb), "three": (pa, pb, pd_), "half": pa + pd_ / 2}
    out["Elo"] = {"two": x["elo_A"].to_numpy(float)}
    out["coin"] = {"two": np.full(len(x), 0.5), "half": np.full(len(x), 0.5)}
    return out


# %% accuracy against each source and the consensus


def accuracy(o, F, entries, n_boot=N_BOOT):
    """Per state, source and kind of score: each forecaster's log loss and Brier on the matches that source
    prices, and its log-loss difference from the market (negative: better than the market) with a paired
    bootstrap interval."""
    rows = []
    for (st, src), g in o.groupby(["state", "source"], sort=False):
        x = g.merge(F, on="match_id")
        res = x["res"].to_numpy()
        masks = {"two": x["two"].notna().to_numpy() & np.isin(res, ["A", "B"]), "three": x["pD"].notna().to_numpy(),
                 "half": (x["structure"] == "two_way_half").to_numpy()}
        fc = forecasters(x, entries)
        for kind, k in masks.items():
            if not k.any():
                continue
            cut = lambda p: tuple(v[k] for v in p) if kind == "three" else p[k]
            lm, _ = losses(kind, cut(fc["market"][kind]), res[k])
            for name, f in fc.items():
                if kind not in f:
                    continue
                ll, br = losses(kind, cut(f[kind]), res[k])
                m, lo, hi = boot_mean(ll - lm, n_boot) if name != "market" else (np.nan,) * 3
                rows.append(dict(state=st, source=src, kind=kind, forecaster=name, n=int(k.sum()), log_loss=ll.mean(), brier=br.mean(),
                                 minus_market=m, lo=lo, hi=hi, toss_known=int(x.loc[k, "toss"].sum())))
    return pd.DataFrame(rows)


# %% calibration


def calibration(o, F, entries):
    """On the consensus, decided matches, per state and forecaster: logistic recalibration y ~ a + b logit(p)
    (a = 0, b = 1 is calibrated; b < 1 too sure), favourites by quoted chance, and draws quoted against actual."""
    rows, bins = [], []
    for st, g in o[o["source"] == "consensus"].groupby("state", sort=False):
        x = g.merge(F, on="match_id")
        res = x["res"].to_numpy()
        k = x["two"].notna().to_numpy() & np.isin(res, ["A", "B"])
        y = (res[k] == "A").astype(float)
        fc = forecasters(x, entries)
        for name, f in fc.items():
            if name == "coin":
                continue
            p = f["two"][k]
            X = np.column_stack([np.ones(k.sum()), scoring.logit(p)])
            b = scoring.logistic(X, y)
            pr = 1 / (1 + np.exp(-X @ b))
            se = np.sqrt(np.diag(np.linalg.pinv((X * (pr * (1 - pr))[:, None]).T @ X)))
            r = dict(state=st, forecaster=name, n=int(k.sum()), intercept=b[0], intercept_se=se[0], slope=b[1], slope_se=se[1],
                     fav_said=scoring.favourite(p, y)[0], fav_won=scoring.favourite(p, y)[1])
            if "three" in f:
                d = f["three"][2]
                kd = ~np.isnan(d) & x["pD"].notna().to_numpy()
                r.update(draw_n=int(kd.sum()), draw_said=float(np.mean(d[kd])), draw_was=float(np.mean(res[kd] == "draw")))
            rows.append(r)
            bins.append(scoring.calibration_table(p, y, (0.5, 0.6, 0.7, 1.0001)).assign(state=st, forecaster=name))
    return pd.DataFrame(rows), pd.concat(bins, ignore_index=True) if bins else pd.DataFrame()


# %% information: does the model add to the market, and the market to the model?


def loo_stack(cols, y):
    """Logistic blend without intercept on log-odds: coefficients, standard errors, in-sample loss per match and
    leave-one-match-out loss per match."""
    X = np.column_stack([scoring.logit(c) for c in cols])
    b = scoring.logistic(X, y)
    pr = 1 / (1 + np.exp(-X @ b))
    se = np.sqrt(np.diag(np.linalg.pinv((X * (pr * (1 - pr))[:, None]).T @ X)))
    z = X @ b
    ins = np.logaddexp(0, z) - y * z
    oos = np.empty(len(y))
    for i in range(len(y)):
        m = np.arange(len(y)) != i
        zi = X[i] @ scoring.logistic(X[m], y[m])
        oos[i] = np.logaddexp(0, zi) - y[i] * zi
    return b, se, ins, oos


def information(o, F, entries, n_boot=N_BOOT):
    """Per state and forecaster f (entries and Elo), against the two-way consensus on decided matches: market
    alone, f alone and both. LR = likelihood-ratio test (1 df) of adding f to the market (p_f_adds) and the
    market to f (p_market_adds); loo_gain_* = leave-one-out loss of the blend minus the single forecaster's
    (negative: the other one adds) with a bootstrap interval."""
    rows = []
    for st, g in o[o["source"] == "consensus"].groupby("state", sort=False):
        x = g.merge(F, on="match_id")
        res = x["res"].to_numpy()
        k = x["two"].notna().to_numpy() & np.isin(res, ["A", "B"])
        y = (res[k] == "A").astype(float)
        fc = forecasters(x, entries)
        mk = fc["market"]["two"][k]
        _, _, im, om = loo_stack([mk], y)
        for name in [*entries, "Elo"]:
            p = fc[name]["two"][k]
            _, _, i_f, o_f = loo_stack([p], y)
            b, se, ib, ob = loo_stack([mk, p], y)
            lr_f, lr_m = 2 * (im.sum() - ib.sum()), 2 * (i_f.sum() - ib.sum())
            gf, gm = boot_mean(ob - om, n_boot), boot_mean(ob - o_f, n_boot)
            rows.append(dict(state=st, forecaster=name, n=int(k.sum()), coef_market=b[0], se_market=se[0], coef_model=b[1], se_model=se[1],
                             loo_market=om.mean(), loo_model=o_f.mean(), loo_both=ob.mean(),
                             p_model_adds=float(chi2.sf(max(lr_f, 0), 1)), p_market_adds=float(chi2.sf(max(lr_m, 0), 1)),
                             loo_gain_over_market=fmt(*gf), loo_gain_over_model=fmt(*gm)))
    return pd.DataFrame(rows)


# %% betting


def cost(source, raw, spread=np.nan):
    """Cost-inclusive price of a contract paying 1 (stake per unit of gross payout)."""
    if source == "kalshi":
        ask = min(raw + (spread / 2 if np.isfinite(spread) else POLY_HALF_SPREAD), MAX_PRICE)
        return ask + KALSHI_FEE * ask * (1 - ask)
    if source == "polymarket":
        return min(raw + POLY_HALF_SPREAD, MAX_PRICE)
    if source == "betfair":
        od = 1 / raw
        return 1 / (1 + (od - 1) * (1 - BETFAIR_COMMISSION))
    if source in BOOKMAKERS:
        return raw
    raise ValueError(f"no cost rule for {source}")


def best_offers(g):
    """Cheapest cost-inclusive price per payoff over the venues in g: {payoff: (cost, source)}."""
    best = {}
    for r in g.itertuples():
        for pay, col in OFFERS.get(r.structure, ()):
            raw = getattr(r, col)
            if not np.isfinite(raw) or raw <= 0:
                continue
            c = cost(r.source, raw, r.spread)
            if pay not in best or c < best[pay][0]:
                best[pay] = (c, r.source)
    return best


def kelly(p3, pay, c):
    """Kelly fraction for one contract bought at c paying pay (A, B, draw) under probabilities p3."""
    p3, ret = np.asarray(p3, float), np.asarray(pay, float) / c - 1
    if p3 @ ret <= 0:
        return 0.0
    r = minimize_scalar(lambda f: -(p3 * np.log1p(np.maximum(f * ret, -1 + 1e-12))).sum(), bounds=(0, 0.999), method="bounded")
    return float(r.x)


def bets(o, F, entries, edges=EDGES):
    """Bet ledger. At h24 every price is bettable with the pre-toss forecast; at the close only prices that saw the
    toss, with the toss-known forecast. CLV columns are filled for h24 bets."""
    rows = []
    mk = o[o["source"] != "consensus"].merge(F, on="match_id")
    close = {mid: usable(g) for mid, g in mk[mk["state"] == "close"].groupby("match_id")}
    for (st, mid), g in mk.groupby(["state", "match_id"], sort=False):
        g = g[g["toss"]] if st == "close" else g
        if not len(g):
            continue
        offers, f0 = best_offers(g), g.iloc[0]
        res = f0["res"]
        got = np.array([res == "A", res == "B", res not in ("A", "B")], float)
        for e in entries:
            p3 = np.array([v[0] for v in probs(g.iloc[:1], e, [st == "close"])])
            cand = sorted(((p3 @ payoff(k, c) - c, k, c, s) for k, (c, s) in offers.items()), reverse=True)
            if not cand:
                continue
            edge, pay, c, src = cand[0]
            w = payoff(pay, c)
            fk = min(KELLY_FRACTION * kelly(p3, w, c), KELLY_CAP)
            vc = fair_value(close[mid], pay, c) if st == "h24" and mid in close else np.nan
            v24 = fair_value(g, pay, c) if st == "h24" else np.nan
            for t in edges:
                if edge > t:
                    rows.append(dict(state=st, entry=e, edge_min=t, match_id=mid, date=f0["date"], payoff=pay, source=src, price=c,
                                     model_p=float(p3 @ w), edge=edge, paid=float(got @ w), ret=float(got @ w) / c - 1, kelly_f=fk,
                                     fair_h24=v24, fair_close=vc, clv=vc / c - 1, move=vc - v24))
    return pd.DataFrame(rows)


def bet_mix(B, edge=PRIMARY_EDGE):
    """Bets at the headline edge by state, entry, payoff and venue: count, mean edge, mean return, mean move."""
    if B is None or not len(B):
        return pd.DataFrame()
    return (B[B["edge_min"] == edge].groupby(["state", "entry", "payoff", "source"])
            .agg(bets=("ret", "size"), edge=("edge", "mean"), ret=("ret", "mean"), move=("move", "mean")).reset_index())


def kelly_path(b):
    """Bankroll from 1 staking kelly_f of the current bankroll on each bet in date order: (turnover, final, profit
    per bet in bankroll units)."""
    bank, turn, prof = 1.0, 0.0, []
    for r in b.sort_values("date").itertuples():
        s = r.kelly_f * bank
        turn += s
        prof.append(s * r.ret)
        bank += s * r.ret
    return turn, bank, np.array(prof)


def betting(B, n_boot=N_BOOT):
    """Per state, entry and edge threshold: bets, flat-stake return on stake, quarter-Kelly turnover, final bankroll
    and return on turnover, and for h24 bets closing-line value and the move toward the model, with intervals."""
    rows = []
    if not len(B):
        return pd.DataFrame()
    for (st, e, t), b in B.groupby(["state", "entry", "edge_min"], sort=False):
        r = dict(state=st, entry=e, edge_min=t, bets=len(b), wins=int((b["paid"] > 0).sum()), mean_price=b["price"].mean(),
                 mean_edge=b["edge"].mean(), turnover_flat=float(len(b)), profit_flat=b["ret"].sum())
        r["roi_flat"], r["roi_lo"], r["roi_hi"] = boot_mean(b["ret"], n_boot)
        turn, bank, prof = kelly_path(b)
        stake = b.sort_values("date")["kelly_f"].to_numpy()
        r.update(turnover_kelly=turn, bankroll_kelly=bank)
        r["roi_kelly"], r["roi_kelly_lo"], r["roi_kelly_hi"] = boot_ratio(b.sort_values("date")["kelly_f"] * b.sort_values("date")["ret"], stake, n_boot)
        c = b["clv"].dropna()
        if len(c):
            r["clv_n"] = len(c)
            r["clv"], r["clv_lo"], r["clv_hi"] = boot_mean(c, n_boot)
            r["move"], r["move_lo"], r["move_hi"] = boot_mean(b["move"].dropna(), n_boot)
            r["move_toward_share"] = float((b["move"].dropna() > 0).mean())
        rows.append(r)
    return pd.DataFrame(rows)


def movement(o, F, entries, n_boot=N_BOOT):
    """Did the market move toward the model between h24 and the close? On every match with a two-way consensus at
    both: y = logit(close) - logit(h24), x = logit(model pre-toss) - logit(h24); OLS slope with intercept and a
    bootstrap interval over matches. Positive slope: the close moved toward the model."""
    c = o[o["source"] == "consensus"].pivot_table(index="match_id", columns="state", values="two")
    if not {"h24", "close"} <= set(c.columns):
        return pd.DataFrame()
    c = c.dropna().reset_index().merge(F, on="match_id")
    rows = []
    for e in [*entries, "Elo"]:
        p = c["elo_A"].to_numpy(float) if e == "Elo" else scoring.two_way(c[f"{e}|p_A"], c[f"{e}|p_B"])
        x, y = scoring.logit(p) - scoring.logit(c["h24"]), scoring.logit(c["close"]) - scoring.logit(c["h24"])
        sl = lambda i: np.polyfit(x[i], y[i], 1)[0] if np.ptp(x[i]) > 0 else np.nan
        s = sl(np.arange(len(x)))
        bs = np.array([sl(i) for i in np.random.default_rng(0).integers(0, len(x), (min(n_boot, 4000), len(x)))])
        lo, hi = np.nanpercentile(bs, [2.5, 97.5])
        rows.append(dict(forecaster=e, n=len(x), slope=s, lo=lo, hi=hi, sd_gap=float(np.std(x)), sd_move=float(np.std(y)),
                         share_same_sign=float(np.mean(np.sign(x) == np.sign(y)))))
    return pd.DataFrame(rows)


# %% power


def n_needed(sd, delta):
    """Observations for a two-sided 5% test of a mean difference delta to have 80% power, at per-observation sd."""
    return float(np.ceil((Z80 * sd / delta) ** 2))


def mde(sd, n):
    """Smallest mean difference found 80% of the time with n observations (two-sided 5%)."""
    return float(Z80 * sd / np.sqrt(n))


def power(o, F, entries, B, sizes=(44, 300, 500)):
    """Priced Tests needed to tell a forecaster from the closing consensus, at the per-match standard deviation of
    the two-way log-loss difference seen here (current model, Elo, and Kalshi against Polymarket as a forecaster
    close to the market); and for h24 bets at the headline edge, the flat-stake return, closing-line value and
    move per bet. One row per measure, forecaster and difference delta; mde_at_N = smallest difference found 80%
    of the time with N priced Tests."""
    x = o[(o["source"] == "consensus") & (o["state"] == "close")].merge(F, on="match_id")
    res = x["res"].to_numpy()
    k = x["two"].notna().to_numpy() & np.isin(res, ["A", "B"])
    y = (res[k] == "A").astype(float)
    lm = scoring.ll2_each(x["two"].to_numpy(float)[k], y)
    fc = forecasters(x, entries)
    sds = {name: np.std(scoring.ll2_each(fc[name]["two"][k], y) - lm, ddof=1) for name in [*entries, "Elo"]}
    w = o[(o["state"] == "close") & o["source"].isin(["kalshi", "polymarket"])].pivot_table(index="match_id", columns="source", values="two")
    w = w.dropna().reset_index().merge(F[["match_id", "res"]], on="match_id") if {"kalshi", "polymarket"} <= set(w.columns) else pd.DataFrame()
    w = w[w["res"].isin(["A", "B"])] if len(w) else w
    if len(w) > 2:
        yy = (w["res"] == "A").astype(float).to_numpy()
        sds["Kalshi v Polymarket"] = np.std(scoring.ll2_each(w["kalshi"], yy) - scoring.ll2_each(w["polymarket"], yy), ddof=1)
    rows = []
    add = lambda measure, who, sd, per, deltas: rows.extend(
        dict(measure=measure, against=who, sd_per_obs=float(sd), obs_per_test=per, delta=d, tests_needed=n_needed(sd, d) / per,
             **{f"mde_at_{n}": mde(sd, n * per) for n in sizes}) for d in deltas)
    dec = k.sum() / max(len(x), 1)
    for name, sd in sds.items():
        add("two-way log loss v closing consensus", name, sd, dec, (0.01, 0.02, 0.03))
    if B is not None and len(B):
        n24 = o[(o["source"] != "consensus") & (o["state"] == "h24")]["match_id"].nunique()
        for e, b in B[(B["edge_min"] == PRIMARY_EDGE) & (B["state"] == "h24")].groupby("entry"):
            for col, lab, ds in (("ret", "flat return per bet", (0.05, 0.10, 0.20)), ("clv", "closing-line value per bet", (0.01, 0.02, 0.03)),
                                 ("move", "move toward model per bet", (0.005, 0.01, 0.02))):
                v = b[col].dropna()
                if len(v) >= 3 and n24:
                    add(f"{lab} (h24, edge > {PRIMARY_EDGE})", e, v.std(ddof=1), len(v) / n24, ds)
    return pd.DataFrame(rows)


# %% run


def run(F, prices, entries, n_boot=N_BOOT):
    """Every table, from the forecasts F (load_forecasts format) and the price table (load_prices(state=None))."""
    o = orient(prices[prices["state"].isin(STATES)], F)
    o = pd.concat([o, consensus(o)], ignore_index=True)
    B = bets(o, F, entries)
    cal, bins = calibration(o, F, entries)
    out = dict(coverage=coverage(o, F), accuracy=accuracy(o, F, entries, n_boot), calibration=cal, calibration_bins=bins,
               information=information(o, F, entries, n_boot), betting=betting(B, n_boot), bets=B,
               bet_mix=bet_mix(B), movement=movement(o, F, entries, n_boot), power=power(o, F, entries, B), prices=o)
    return out


def coverage(o, F):
    x = o.merge(F[["match_id", "res"]], on="match_id")
    return (x.assign(decided=x["res"].isin(["A", "B"]), three=x["pD"].notna(), toss_known=x["toss"])
            .groupby(["state", "source"]).agg(matches=("match_id", "nunique"), decided=("decided", "sum"), three_way=("three", "sum"),
                                                toss_known=("toss_known", "sum")).reset_index())


def show(t, title, cols=None, d=3):
    print(f"\n== {title}")
    if t is None or not len(t):
        print("  (none)")
        return
    t = t[[c for c in cols if c in t]] if cols else t
    print(t.round(d).to_string(index=False))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m models.intl.market.score")
    ap.add_argument("entries", nargs="+")
    ap.add_argument("--prices")
    ap.add_argument("--out")
    ap.add_argument("--boot", type=int, default=N_BOOT)
    ap.add_argument("--sources", help="comma-separated: score against these sources only")
    a = ap.parse_args(argv)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 40)
    F = load_forecasts(a.entries)
    prices = load_prices(state=None, path=a.prices)
    if a.sources:
        prices = prices[prices["source"].isin(a.sources.split(","))]
    r = run(F, prices, a.entries, a.boot)
    print(f"{len(F)} backtest Tests; entries {', '.join(a.entries)}; h24 prices against pre-toss forecasts, close prices against "
          f"toss-known ones where the price saw the toss. Intervals: 95% bootstrap, {a.boot} resamples.")
    show(r["coverage"], "priced matches by state and source")
    acc = r["accuracy"].assign(minus_market=lambda t: [fmt(m, l, h) for m, l, h in zip(t.minus_market, t.lo, t.hi)])
    for kind, lab in (("two", "two-way (decided matches)"), ("three", "three-way"), ("half", "draw settles half")):
        show(acc[acc["kind"] == kind], f"accuracy, {lab}: minus_market = mean log-loss difference from that source [95%]",
             ["state", "source", "forecaster", "n", "toss_known", "log_loss", "brier", "minus_market"])
    show(r["calibration"], "calibration on the consensus, decided matches (y ~ a + b logit p)")
    show(r["calibration_bins"], "favourites by quoted chance, consensus matches", ["state", "forecaster", "bin", "n", "said", "won"])
    show(r["information"], "information: logistic stack on log-odds with the consensus, leave one match out")
    show(r["betting"], "betting (one bet per match; flat and quarter Kelly; costs included)",
         ["state", "entry", "edge_min", "bets", "wins", "mean_price", "mean_edge", "profit_flat", "roi_flat", "roi_lo", "roi_hi",
          "turnover_kelly", "bankroll_kelly", "roi_kelly", "roi_kelly_lo", "roi_kelly_hi", "clv_n", "clv", "clv_lo", "clv_hi",
          "move", "move_lo", "move_hi", "move_toward_share"])
    show(r["bet_mix"], f"bets at edge > {PRIMARY_EDGE} by payoff and venue")
    show(r["movement"], "movement: close minus h24 consensus (two-way log-odds) on model minus h24")
    show(r["power"], "power: priced Tests needed for 80% power at 5% (two-sided); mde_at_N: smallest difference found with N priced Tests", d=4)
    out = Path(a.out) if a.out else OUT / ("+".join(e.replace(":", "-") for e in a.entries) + ("@" + a.sources.replace(",", "+") if a.sources else ""))
    out.mkdir(parents=True, exist_ok=True)
    for k, t in r.items():
        t.to_csv(out / f"{k}.csv", index=False, float_format="%.6g")
    (out / "meta.json").write_text(json.dumps(dict(entries=a.entries, prices=a.prices or "data/markets/test/prices.csv.gz", n_boot=a.boot,
                                                   sources=a.sources or "all",
                                                   matches=len(F), edges=EDGES, primary_edge=PRIMARY_EDGE, kelly=[KELLY_FRACTION, KELLY_CAP],
                                                   toss_min=TOSS_MIN, poly_half_spread=POLY_HALF_SPREAD, kalshi_fee=KALSHI_FEE,
                                                   betfair_commission=BETFAIR_COMMISSION), indent=1))
    print(f"\nwrote {out}")
    return r


if __name__ == "__main__":
    main(sys.argv[1:])
