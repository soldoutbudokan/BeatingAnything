"""Vectorised ball-by-ball T20 match simulator driven by the exported sim_params.json.

The JS engine (docs/models/ipl/sim.js) implements the same logic; keep the two in step.
"""
# %% imports
import json

import numpy as np

from models.ipl.captain import Attack
from models.ipl.config import CLASSES, EXPORT
from models.ipl.crease import pair_group, pair_rows
from models.ipl.nextin import Order

C = {c: i for i, c in enumerate(CLASSES)}
NC = len(CLASSES)
BAT_RUNS = np.array([0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 6])
TOP_THRESH = [10, 20, 30, 40, 50, 75, 100]


# %% params


class Params:
    def __init__(self, raw):
        self.raw = raw
        self.base = np.asarray(raw["base"], float).reshape(raw.get("base_shape") or (2, 20, 8, NC))    # innings, over, wickets down
        self.bf = np.asarray(raw["bf"], float).reshape(3, 9, NC)
        self.chase = np.asarray(raw["chase"], float).reshape(3, 8, NC)
        self.chase_w = (np.asarray(raw["chase_w"], float).reshape(3, 8, 3, NC) if raw.get("chase_w") else None)
        self.chase_hi = (np.asarray(raw["chase_hi"], float).reshape(3, 2, NC) if raw.get("chase_hi") else None)
        self.bf_edges = np.asarray(raw["bf_edges"])
        self.rrr_edges = np.asarray(raw["rrr_edges"], float)
        self.early_bf = raw["early_bf"]
        self.sub = {k: np.asarray(v, float) for k, v in raw["sub"].items()}
        self.sub_lhb = {k: np.asarray(v, float) for k, v in raw["sub_lhb"].items()}
        self.sub_phase = {k: np.asarray(v, float) for k, v in raw["sub_phase"].items()}
        self.env = {k: np.asarray(v, float) for k, v in raw["env"].items()}
        self.env_phase = {k: np.asarray(v, float) for k, v in raw.get("env_phase", {}).items()}
        # innings-specific phase environment (supersedes env_phase when present): [2][3][11]
        for k, v in raw.get("env_phase_inn", {}).items():
            self.env_phase[k] = np.asarray(v, float)
        self.pairs = raw.get("pairs", {})
        self.cond_tbl = raw.get("conditions", {})
        ms = raw.get("match_shock") or {"sd": 0.0, "dir": [0.0] * NC}
        self.shock_sd, self.shock_dir = float(ms["sd"]), np.asarray(ms["dir"], float)
        self.shock_inn_sd = float(ms.get("innings_sd", 0.0))
        self.ex = raw["extras"]
        # optional tables, 11 a row (what they mean: docs/models/cricket/sim.js), and swings {what: rows of log-odds} in place of match_shock
        self.more = {k: np.asarray(raw[k], float).reshape(-1, NC) for k in ("since", "pair", "farm", "had", "mark", "fresh", "spin_ov", "free_hit", "last_ball")
                     if raw.get(k) is not None}
        self.home = {k: np.asarray(v, float) for k, v in (raw.get("ha") or {}).items()}
        self.new = {}                  # {man: {"bat": …, "bowl": …}} for men the parameters do not hold (models/ipl/newmen.py)
        self.swings = {k: np.asarray(v, float).reshape(-1, NC) for k, v in raw["swings"].items()} if raw.get("swings") else None
        if self.swings and set(self.swings) - set(SWINGS):
            raise ValueError(f"unknown swing in sim_params: {sorted(set(self.swings) - set(SWINGS))}")

    @classmethod
    def load(cls, path=None):
        return cls(json.loads((path or EXPORT / "sim_params.json").read_text()))

    def batter(self, pid):
        return self.raw["batters"].get(pid) or self.new.get(pid, {}).get("bat") or self.raw["batter_priors"]["middle"]

    def bowler(self, pid):
        return self.raw["bowlers"].get(pid) or self.new.get(pid, {}).get("bowl") or self.raw["bowler_priors"]["pace_reg"]


SWINGS = ("match", "side", "inn", "short", "bat", "bowl", "spell", "bat_doubt", "bowl_doubt")


# %% bowling schedule (captain heuristic; mirrored in sim.js)
PHASE_OF = [0] * 6 + [1] * 9 + [2] * 5


def bowling_schedule(plan, n_overs=20):
    """plan: list of dicts {id, pp, mid, death} (overs per phase). Returns list of bowler ids, one per over.

    Greedy: each over goes to the feasible bowler with the most remaining overs planned for that phase
    (ties: most remaining overall). Feasible = not the previous over's bowler, under 4 overs, and the
    remaining quotas can still be scheduled without consecutive overs.
    """
    ids = [p["id"] for p in plan]
    nb = len(ids)
    ph_q = np.array([[p.get("pp", 0), p.get("mid", 0), p.get("death", 0)] for p in plan], float)
    cap = np.minimum(4, np.round(ph_q.sum(1))).astype(int)
    if cap.sum() < n_overs:  # top up quotas so 20 overs can be bowled
        order = np.argsort(-ph_q.sum(1), kind="stable")
        i = 0
        while cap.sum() < n_overs and i < 200:
            j = order[i % nb]
            if cap[j] < 4:
                cap[j] += 1
            i += 1
    used = np.zeros(nb, int)
    phase_used = np.zeros((nb, 3))
    sched = []
    last = -1
    for o in range(n_overs):
        ph = PHASE_OF[o] if n_overs == 20 else 2
        R = n_overs - o
        best, best_s = -1, -1e9
        for j in range(nb):
            if j == last or used[j] >= cap[j]:
                continue
            rem = cap - used
            rem[j] -= 1
            R2 = R - 1
            ok = rem.sum() >= R2
            for k in range(nb):
                lim = (R2 // 2) if k == j else ((R2 + 1) // 2)
                if rem[k] > lim:
                    ok = False
                    break
            if not ok:
                continue
            s = (ph_q[j, ph] - phase_used[j, ph]) * 10 + (cap[j] - used[j]) * 0.1 - j * 1e-4
            if s > best_s:
                best, best_s = j, s
        if best < 0:  # fallback: anyone but last
            cands = [j for j in range(nb) if j != last] or [0]
            best = min(cands, key=lambda j: used[j])
        sched.append(ids[best])
        used[best] += 1
        phase_used[best, ph] += 1
        last = best
    return sched


# %% innings engine


def _sample(p, u):
    c = np.cumsum(p, axis=1)
    return np.minimum((c < u[:, None]).sum(1), p.shape[1] - 1)


def _dist(d):
    return np.asarray(d["v"]), np.cumsum(np.asarray(d["p"], float)) / np.sum(d["p"])


def _draw(d, u):
    v, cp = d
    return v[np.minimum(np.searchsorted(cp, u, side="right"), len(v) - 1)]


def draw_swing(P, rng, n, *what):
    """n draws of the swings named, added up: (n, 11) log-odds. One that is not given adds nothing."""
    out = np.zeros((n, NC))
    for k in what:
        if k in P.swings:
            out += rng.standard_normal((n, len(P.swings[k]))) @ P.swings[k]
    return out


def sim_innings(P, rng, n, order, sched, venue, env, inn, target=None, max_wkts=10, max_overs=20,
                track=True, env_ph=None, shock=None, cond=None, home=None, days=None, log=None, coming=None):
    """order: list of 11 batter ids; sched: list of bowler ids (len max_overs), or the captain's Attack, who picks one before every over.
    coming: the side's Order, which picks the man who comes in at a wicket; without it the order is kept to. home: "bat" or "bowl" for the side at
    home. days: (n, 11) log-odds that every ball of a simulation gets (the swings of the match and of the side). log: a list to add the state and the
    chances of every ball to (parity.fit_gap)."""
    nbat = len(order)
    more, sw, raw = P.more, P.swings, P.raw
    bt = [P.batter(b) for b in order]
    BB = np.array([b["b"] for b in bt], float)
    BPH = np.stack([np.array([b["pp"] for b in bt]), np.zeros((nbat, NC)), np.array([b["de"] for b in bt])])
    BSP = np.array([b["sp"] for b in bt], float)
    BEA = np.array([b["ea"] for b in bt], float)
    LHB = np.array([1.0 if b.get("hand") == "L" else 0.0 for b in bt])
    group = pair_group([b.get("ro", 0) for b in bt])
    chosen = isinstance(sched, Attack)
    bowl_ids = sched.ids if chosen else list(dict.fromkeys(sched))
    bix = {b: i for i, b in enumerate(bowl_ids)}
    nbw, bwl = len(bowl_ids), [P.bowler(b) for b in bowl_ids]
    V = venue
    e_wide, e_nb, e_bye, e_ro = (_dist(P.ex["wide_runs"]), _dist(P.ex["nb_bat"]), _dist(P.ex["bye_runs"]),
                                  _dist(P.ex["runout_runs"]))
    q_ro_striker = P.ex["runout_striker"]
    score = np.zeros(n, int)
    wk = np.zeros(n, int)
    legal = np.zeros(n, int)
    stk = np.zeros(n, int)
    nst = np.ones(n, int)
    nxt = np.full(n, 2)
    done = np.zeros(n, bool)
    free = np.zeros(n, bool)
    bf = np.zeros((n, nbat), int)
    br = np.zeros((n, nbat), int)
    b4 = np.zeros((n, nbat), int)
    b6 = np.zeros((n, nbat), int)
    out = np.zeros((n, nbat), bool)
    batted = np.zeros((n, nbat), bool)
    batted[:, 0] = batted[:, 1] = True
    wb = np.zeros((n, nbw), int)
    wr = np.zeros((n, nbw), int)
    ww = np.zeros((n, nbw), int)
    pp_score = np.zeros(n, int)
    ph_runs = np.zeros((n, 3), int)
    ph_wkts = np.zeros((n, 3), int)
    fow1 = np.full(n, -1)
    fours = np.zeros(n, int)
    sixes = np.zeros(n, int)
    wides = np.zeros(n, int)
    extras = np.zeros(n, int)
    ar = np.arange(n)
    tgt = None if target is None else np.broadcast_to(np.asarray(target), (n,))
    since = np.full(n, -1)                       # deliveries since a wicket last fell, -1 up to the first
    lost, strike = P.ex.get("lost"), P.ex.get("strike")
    dA = np.zeros((n, NC)) if days is None else np.asarray(days, float)
    if sw:
        dA = dA + draw_swing(P, rng, n, "inn")
        dB = np.zeros((n, nbat, NC))
        dB[:, 0], dB[:, 1] = draw_swing(P, rng, n, "bat", "bat_doubt"), draw_swing(P, rng, n, "bat", "bat_doubt")
        dW, dP, dH, on, at = np.zeros((n, nbw, NC)), np.zeros((n, nbw, NC)), np.zeros((n, NC)), np.zeros((n, nbw), bool), np.full((n, nbw), -99)
    if chosen:
        sched.begin(n)
        fell, when = np.zeros(n, int), np.zeros((max_overs, nbw))

    def rates(i, o, ph):
        """(batters, 11): what bowler i's balls to each of them have in common in over o."""
        bw, bid = bwl[i], bowl_ids[i]
        spin = 1.0 if bw.get("spin") else 0.0
        eph_t = 0 if env_ph is None else (env_ph[inn - 1][ph] if env_ph.ndim == 3 else env_ph[ph])
        const = (env + eph_t + np.asarray(V["base"]) + (np.asarray(V["i2"]) if inn == 2 else 0) + spin * np.asarray(V["spin"])
                 + P.sub[bw["sub"]] + P.sub_phase[bw["sub"]][ph] + np.asarray(bw["b"]) + (np.asarray(bw["pp"]) if ph == 0 else 0)
                 + (np.asarray(bw["de"]) if ph == 2 else 0))
        lhb_o = P.sub_lhb[bw["sub"]] + np.asarray(bw["lh"])
        if cond is not None:
            const = const + cond["all"] + (cond["spin"] if spin else cond["pace"]) + (cond["i2"] if inn == 2 else cond["i1"])
        if home and P.home:
            const = const + P.home[home + "_home"]
        if "spin_ov" in more and spin and max_overs == 20:
            const = const + more["spin_ov"][o // 2]
        M = const[None, :] + BB + BPH[ph] + spin * BSP + LHB[:, None] * lhb_o[None, :]
        # per-batter bowling-type split and batter x bowler head-to-head (sparse; absent = 0)
        for k, b in enumerate(bt):
            ty = b.get("ty")
            if ty and bw["sub"] in ty:
                M[k] += np.asarray(ty[bw["sub"]])
            h2h = P.pairs.get(order[k])
            if h2h and bid in h2h:
                M[k] += np.asarray(h2h[bid])
        return M

    for o in range(max_overs):
        ph = PHASE_OF[o] if max_overs == 20 else 2
        if chosen:
            j = sched.pick(rng.random(n), o, wb, wr, ww, score, wk, wk - fell, LHB[stk] + LHB[nst])
            when[o] = np.bincount(j[~done], minlength=nbw) / n
            fell, before = wk.copy(), (wr[ar, j], ww[ar, j])
            M = np.stack([rates(i, o, ph) for i in range(nbw)])
        else:
            j = np.full(n, bix[sched[o]])
            M = np.broadcast_to(rates(j[0], o, ph), (nbw, nbat, NC))
        ov = dA
        if sw:
            first = ~on[ar, j]
            if first.any():
                dW[ar[first], j[first]] = draw_swing(P, rng, int(first.sum()), "bowl", "bowl_doubt")
                on[ar, j] = True
            if "short" in sw and o % raw["short_overs"] == 0:
                dH = draw_swing(P, rng, n, "short")
            fresh = o - at[ar, j] > raw.get("spell_gap", 0)
            if "spell" in sw and fresh.any():
                dP[ar[fresh], j[fresh]] = draw_swing(P, rng, int(fresh.sum()), "spell")
            at[ar, j] = o
            ov = dA + dW[ar, j] + dH + dP[ar, j]
        oo = o if max_overs == 20 else 19
        lio = np.zeros(n, int)
        for step in range(30):
            act = ~done & (lio < 6)
            if not act.any():
                break
            idx = ar[act]
            s, w = stk[idx], j[idx]
            sbf = bf[idx, s]
            lg = P.base[inn - 1, oo, np.minimum(wk[idx], P.base.shape[2] - 1)] + M[w, s] + ov[idx]
            lg += BEA[s] * (sbf < P.early_bf)[:, None]
            bfb = np.searchsorted(P.bf_edges, sbf, side="right") - 1
            lg += P.bf[ph, bfb]
            if shock is not None:
                lg += shock[idx][:, None] * P.shock_dir[None, :]
            if tgt is not None:
                bl = np.maximum(max_overs * 6 - legal[idx], 1)
                rrr = (tgt[idx] - score[idx]) * 6.0 / bl
                rb = np.searchsorted(P.rrr_edges, rrr, side="right")
                lg += P.chase[ph, np.clip(rb, 0, 7)]
                if P.chase_hi is not None:  # required rate 20-24 / 24+ (finer than the 17+ bucket)
                    hb = np.where(rrr >= 24, 1, np.where(rrr >= 20, 0, -1))
                    m_ = hb >= 0
                    if m_.any():
                        lg[m_] += P.chase_hi[ph, hb[m_]]
                if P.chase_w is not None:  # chase pressure x wickets in hand (1-3, 4-6, 7-10)
                    wih = 10 - wk[idx]
                    wb3 = np.where(wih <= 3, 0, np.where(wih <= 6, 1, 2))
                    lg += P.chase_w[ph, np.clip(rb, 0, 7), wb3]
            if sw:
                lg += dB[idx, s]
            if "since" in more:                  # the new man's rows, then those of the one who stayed
                si, edges = since[idx], np.asarray(raw["since_edges"])
                m_ = (si >= 0) & (si < raw["since_end"])
                lg[m_] += more["since"][((sbf > si) * len(edges) + np.searchsorted(edges, si, side="right") - 1)[m_]]
            if "pair" in more:
                pair, farm = pair_rows(group[s], group[nst[idx]], lio[idx])
                lg[pair >= 0] += more["pair"][pair[pair >= 0]]
                lg[farm >= 0] += more["farm"][farm[farm >= 0]]
            if "had" in more:
                lg += more["had"][lio[idx]]
            if "mark" in more:
                mk = np.searchsorted(raw["mark_edges"], br[idx, s], side="right") - 1
                lg[mk >= 0] += more["mark"][mk[mk >= 0]]
            if "fresh" in more:
                lg += np.where((wb[idx, w] < 6)[:, None], more["fresh"][(wb[idx, w] > 0).astype(int)], 0.0)
            fh = free[idx]
            if "free_hit" in more:
                lg[fh] += more["free_hit"][0]
            if "last_ball" in more and inn == 1 and max_overs == 20:
                lg[legal[idx] == 119] += more["last_ball"][0]
            lg[fh, C["wicket"]] = -50
            if step >= 14:  # pathological extras run: force a legal ball
                lg[:, C["wide"]] = -50
                lg[:, C["noball"]] = -50
            lg -= lg.max(1, keepdims=True)
            p = np.exp(lg)
            p /= p.sum(1, keepdims=True)
            if log is not None and step < 14:
                log.append((dict(inn=inn, over=o, bowler=np.asarray(bowl_ids, object)[w], batter=s, partner=nst[idx], over_had=lio[idx], legal_before=legal[idx], wkts_before=wk[idx],
                                 score_before=score[idx], bf_before=sbf, brun_before=br[idx, s], since_w=since[idx], bowl_legal_before=wb[idx, w], free_hit=fh,
                                 target=np.nan if tgt is None else tgt[idx]), p))
            k = _sample(p, rng.random(len(idx)))
            runs = np.zeros(len(idx), int)     # total runs to the score
            batr = BAT_RUNS[k].copy()          # runs to batter
            ran = batr.copy()                  # runs physically run (for strike rotation)
            conc = np.zeros(len(idx), int)     # runs against bowler
            isl = k > C["noball"]              # legal delivery
            gone = np.where(k == C["wicket"], 1, np.where(k == C["runout"], 2, 0))    # out to the bowler, run out
            if lost:                           # a man can also go off a wide or a no-ball, but is not stumped off a free hit
                u = rng.random(len(idx))
                for name in ("wide", "noball"):
                    st, ro = lost[name]
                    gone = np.where(k == C[name], np.where(u < st, np.where(fh, 0, 1), np.where(u < st + ro, 2, 0)), gone)
            m = k == C["wide"]
            if m.any():
                wrn = np.where(gone[m] == 1, 1, _draw(e_wide, rng.random(m.sum())))
                runs[m] = wrn
                conc[m] = wrn
                ran[m] = np.where(wrn == 5, 0, wrn - 1)
            m = k == C["noball"]
            if m.any():
                nbr = _draw(e_nb, rng.random(m.sum()))
                batr[m] = nbr
                ran[m] = np.where((nbr == 4) | (nbr == 6), 0, nbr)
                runs[m] = 1 + nbr
                conc[m] = 1 + nbr
            m = k == C["byes"]
            if m.any():
                byr = _draw(e_bye, rng.random(m.sum()))
                runs[m] = byr
                ran[m] = np.where(byr == 4, 0, byr)
            m = k == C["runout"]
            if m.any():
                ror = _draw(e_ro, rng.random(m.sum()))
                batr[m] = ror
                ran[m] = ror
            bat_scoring = (k >= C["r0"]) | (k == C["noball"]) | (k == C["runout"])
            runs = np.where(bat_scoring & (k != C["noball"]), batr, runs)
            conc = np.where(bat_scoring & (k != C["noball"]), batr, conc)
            # batter stats
            br[idx, s] += np.where(bat_scoring, batr, 0)
            bf[idx, s] += (k != C["wide"]).astype(int)
            b4[idx, s] += (batr == 4) & bat_scoring & (k != C["runout"])
            b6[idx, s] += (batr == 6) & bat_scoring & (k != C["runout"])
            fours[idx] += (batr == 4) & bat_scoring & (k != C["runout"])
            sixes[idx] += (batr == 6) & bat_scoring & (k != C["runout"])
            wides[idx] += (k == C["wide"])
            extras[idx] += np.where((k <= C["byes"]), np.where(k == C["noball"], 1, runs), 0)
            score[idx] += runs
            ph_runs[idx, ph] += runs
            wb[idx, w] += isl
            wr[idx, w] += conc
            ww[idx, w] += (gone == 1)
            legal[idx] += isl
            lio[idx] += isl
            free[idx] = np.where(k == C["noball"], True, np.where(isl, False, free[idx]))
            since[idx] += since[idx] >= 0
            # strike rotation from runs run
            odd = (ran % 2) == 1
            a, bb = stk[idx].copy(), nst[idx].copy()
            stk[idx] = np.where(odd, bb, a)
            nst[idx] = np.where(odd, a, bb)
            # dismissals
            wkt = gone > 0
            if wkt.any():
                wi = idx[wkt]
                ro = gone[wkt] == 2
                since[wi] = 0
                # bowler wicket: striker (the batter who faced) is out; runout: striker w.p. q
                faced = s[wkt]
                ro_striker = rng.random(len(wi)) < q_ro_striker
                # after rotation the facing batter may be at either end
                victim = np.where(ro & ~ro_striker, np.where(stk[wi] == faced, nst[wi], stk[wi]), faced)
                out[wi, victim] = True
                fw = fow1[wi] < 0
                fow1[wi[fw]] = score[wi[fw]]
                wk[wi] += 1
                ph_wkts[wi, ph] += 1
                newb = nxt[wi].copy()
                can = newb < nbat
                at_stk = stk[wi] == victim
                if coming is not None and can.any():
                    c = wi[can]
                    newb[can] = coming.pick(rng.random(len(c)), batted[c], legal[c], wk[c], np.where(at_stk, nst[wi], stk[wi])[can])
                nb_ = np.minimum(newb, nbat - 1)
                if strike:                     # the men may have crossed before he was out
                    stay = np.where(at_stk, nst[wi], stk[wi])
                    face = np.where(ro, np.asarray(strike["runout"])[np.minimum(ran[wkt], 2), (victim != faced).astype(int)], strike["wicket"])
                    at_stk = rng.random(len(wi)) < face
                    stk[wi], nst[wi] = np.where(can, np.where(at_stk, nb_, stay), stk[wi]), np.where(can, np.where(at_stk, stay, nb_), nst[wi])
                else:
                    stk[wi] = np.where(at_stk & can, nb_, stk[wi])
                    nst[wi] = np.where(~at_stk & can, nb_, nst[wi])
                batted[wi[can], nb_[can]] = True
                if sw:
                    dB[wi[can], nb_[can]] = draw_swing(P, rng, int(can.sum()), "bat", "bat_doubt")
                nxt[wi] += 1
                done[wi] |= (wk[wi] >= min(max_wkts, nbat - 1))
            if tgt is not None:
                done[idx] |= score[idx] >= tgt[idx]
        if chosen:
            sched.bowled(o, j, wr[ar, j] - before[0], ww[ar, j] - before[1])
        if o == 5:
            pp_score[:] = score
        # end of over: swap strike
        a = stk.copy()
        stk = np.where(done, stk, nst)
        nst = np.where(done, nst, a)
        done |= legal >= max_overs * 6
    if max_overs < 6:
        pp_score[:] = score
    fow1 = np.where(fow1 < 0, score, fow1)
    res = dict(score=score, wk=wk, legal=legal, pp=pp_score, fow1=fow1, fours=fours, sixes=sixes,
               wides=wides, extras=extras, ph_runs=ph_runs, ph_wkts=ph_wkts)
    if track:
        res.update(bat_runs=br, bat_balls=bf, bat_4=b4, bat_6=b6, bat_out=out, batted=batted,
                   bowl_ids=bowl_ids, bowl_balls=wb, bowl_runs=wr, bowl_wkts=ww)
        if chosen:
            res["bowl_when"] = when              # (overs, men): how often each bowled each over
    return res


def innings_shocks(P, rng, n, shock):
    """Shared match shock plus an independent innings-level shock (both along match_shock.dir)."""
    if P.shock_inn_sd <= 0:
        return shock, shock
    base = shock if shock is not None else np.zeros(n)
    return base + rng.standard_normal(n) * P.shock_inn_sd, base + rng.standard_normal(n) * P.shock_inn_sd


# %% user conditions


def condition_terms(P, conditions):
    """conditions: e.g. {"pitch": "slow_low", "dew": "heavy"}; options and their logit shifts are in
    sim_params.conditions[group][option] = {all, pace, spin, i1, i2} (any subset). Returns summed 11-vectors."""
    if not conditions:
        return None
    out = {k: np.zeros(NC) for k in ("all", "pace", "spin", "i1", "i2")}
    for g, opt in conditions.items():
        t = P.cond_tbl.get(g, {}).get(opt)
        if t is None:
            raise ValueError(f"unknown condition {g}={opt}")
        for k, v in t.items():
            if k in out:
                out[k] = out[k] + np.asarray(v, float)
    return out


# %% match


def team_inputs(P, team):
    """(batting order, who bowls: a list of twenty men, or their captain's Attack where the parameters have his weights)"""
    if P.raw.get("captain") and not team.get("schedule"):
        plan = [{"id": x["id"], "usual": [x["pp"], x["mid"], x["death"]]} for x in team["plan"]]
        return team["order"][:11], Attack(P, team.get("attack") or plan)
    return team["order"][:11], team.get("schedule") or bowling_schedule(team["plan"])


def sent_in(P, team):
    """The side's Order, where the parameters say who comes in next (models/ipl/nextin.py) and its order is not one to be kept to."""
    return Order(P, team["order"][:11], team.get("coming")) if P.raw.get("next") and not team.get("kept") else None


def ground(P, venue_id, season):
    """The terms of a ground; what a season does to spin goes with the ground's own."""
    V = P.raw["venues"].get(venue_id) or P.raw["venue_neutral"]
    if season in P.raw.get("env_spin", {}):
        V = {**V, "spin": (np.asarray(V["spin"]) + np.asarray(P.raw["env_spin"][season])).tolist()}
    return V


def sim_match(P, A, B, venue_id, n=10000, seed=0, bat_first=None, env_key=None, conditions=None, home=None):
    """A, B: dict(name, order=[11 ids], plan=[{id,pp,mid,death}] or schedule=[20 ids], with a captain attack=[{id, usual}], and the usual place and
    time of coming in down the order and how loose the place is, coming=[[place, share of the innings, spread]], if not the men's own;
    kept=True: the men come in as listed, as in a match that has been played).
    bat_first: 'A', 'B' or None (half the sims each way). home: 'A' or 'B' for the side at home."""
    rng = np.random.default_rng(seed)
    ek = env_key or P.raw["default_env"]
    V, env = ground(P, venue_id, ek), P.env[ek]
    eph = P.env_phase.get(ek)
    oa, sa = team_inputs(P, A)
    ob, sb = team_inputs(P, B)
    if bat_first is None:
        h = n // 2
        r1 = sim_match(P, A, B, venue_id, h, seed * 2 + 1, "A", env_key, conditions, home)
        r2 = sim_match(P, A, B, venue_id, n - h, seed * 2 + 2, "B", env_key, conditions, home)
        return _concat(r1, r2)
    first, second = ((("A", oa, sa), ("B", ob, sb)) if bat_first == "A" else (("B", ob, sb), ("A", oa, sa)))
    shock = rng.standard_normal(n) * P.shock_sd if P.shock_sd > 0 else None
    sh1, sh2 = innings_shocks(P, rng, n, shock)
    cond = condition_terms(P, conditions)
    x1, x2 = ({"home": home and ("bat" if home == t[0] else "bowl")} for t in (first, second))
    x1["coming"], x2["coming"] = (sent_in(P, A if t[0] == "A" else B) for t in (first, second))
    if P.swings:                               # what the match has in common, and what either side has when it bats
        day = draw_swing(P, rng, n, "match")
        x1["days"], x2["days"] = day + draw_swing(P, rng, n, "side"), day + draw_swing(P, rng, n, "side")
    i1 = sim_innings(P, rng, n, first[1], second[2], V, env, 1, env_ph=eph, shock=sh1, cond=cond, **x1)
    i2 = sim_innings(P, rng, n, second[1], first[2], V, env, 2, target=i1["score"] + 1, env_ph=eph, shock=sh2,
                     cond=cond, **x2)
    s1, s2 = i1["score"], i2["score"]
    first_wins = (s1 > s2).astype(float)
    tie = s1 == s2
    if tie.any():
        x1, x2 = ({k: v[tie] if k == "days" else v for k, v in x.items() if k != "coming"} for x in (x1, x2))      # three men bat, as they are listed
        first_wins[tie] = super_over(P, rng, tie.sum(), first, second, V, env, eph,
                                     None if shock is None else shock[tie], cond, x1, x2)
    out = {first[0]: i1, second[0]: i2, "first": np.full(n, first[0]), "winA": first_wins if first[0] == "A" else 1 - first_wins,
           "tie": tie}
    return out


def super_over(P, rng, m, first, second, V, env, eph=None, shock=None, cond=None, x1=None, x2=None):
    """Simplified super over: team batting second bats first; top-3 of order; plan's top death bowler. x1, x2: sim_innings' `home` and
    `days` where `first` bats and where `second` does."""
    def death_bowler(team_sched):
        if isinstance(team_sched, Attack):
            return team_sched.ids[int(team_sched.share[:, 2].argmax())]
        last5 = team_sched[15:]
        return max(dict.fromkeys(last5), key=last5.count)
    so1 = sim_innings(P, rng, m, second[1][:3], [death_bowler(first[2])], V, env, 1, max_wkts=2, max_overs=1,
                      track=False, env_ph=eph, shock=shock, cond=cond, **(x2 or {}))
    so2 = sim_innings(P, rng, m, first[1][:3], [death_bowler(second[2])], V, env, 2, target=so1["score"] + 1,
                      max_wkts=2, max_overs=1, track=False, env_ph=eph, shock=shock, cond=cond, **(x1 or {}))
    fw = (so2["score"] > so1["score"]).astype(float)
    t = so2["score"] == so1["score"]
    fw[t] = rng.random(t.sum()) < 0.5
    return fw


def _concat(r1, r2):
    out = {"winA": np.concatenate([r1["winA"], r2["winA"]]), "tie": np.concatenate([r1["tie"], r2["tie"]]),
           "first": np.concatenate([r1["first"], r2["first"]]), "parts": [r1, r2]}
    return out


# %% summaries


def _q(x, qs=(5, 25, 50, 75, 95)):
    return [float(v) for v in np.percentile(x, qs)]


def summarize(res, A, B):
    """Collapse raw sim output into the matchup summary (same structure as sim.js summarize)."""
    parts = res.get("parts", [res])
    out = {"n": int(len(res["winA"])), "p_win_A": float(res["winA"].mean()), "p_tie": float(res["tie"].mean())}
    for side, team in (("A", A), ("B", B)):
        inns = [p[side] for p in parts]
        firsts = [p["first"][0] == side for p in parts]
        cat = lambda k: np.concatenate([i[k] for i in inns])
        tot = cat("score")
        tm = {"total_mean": float(tot.mean()), "total_sd": float(tot.std()), "total_q": _q(tot),
              "wkts_mean": float(cat("wk").mean()), "pp_mean": float(cat("pp").mean()), "pp_q": _q(cat("pp")),
              "fow1_mean": float(cat("fow1").mean()), "fow1_q": _q(cat("fow1")),
              "fours_mean": float(cat("fours").mean()), "sixes_mean": float(cat("sixes").mean()),
              "sixes_q": _q(cat("sixes")), "fours_q": _q(cat("fours")),
              "wides_mean": float(cat("wides").mean()), "extras_mean": float(cat("extras").mean())}
        # batting first / second totals
        for lab, want in (("bat1", True), ("bat2", False)):
            sel = [i["score"] for i, f in zip(inns, firsts) if f == want]
            if sel:
                tm[lab + "_total_mean"] = float(np.concatenate(sel).mean())
        wins = [p["winA"] if side == "A" else 1 - p["winA"] for p in parts]
        for lab, want in (("p_win_bat1", True), ("p_win_bat2", False)):
            sel = [w for w, f in zip(wins, firsts) if f == want]
            if sel:
                tm[lab] = float(np.concatenate(sel).mean())
        # players
        order = team["order"][:11]
        br = cat("bat_runs"); bb = cat("bat_balls"); b4 = cat("bat_4"); b6 = cat("bat_6")
        bo = cat("bat_out"); bt = cat("batted")
        top = br.max(1, keepdims=True)
        istop = (br == top) & bt
        topshare = istop / np.maximum(istop.sum(1, keepdims=True), 1)
        players = {}
        for i, pid in enumerate(order):
            r = br[:, i]
            players[pid] = {"bat_pos": i + 1, "p_bat": float(bt[:, i].mean()), "runs_mean": float(r.mean()),
                            "runs_q": _q(r, (10, 25, 50, 75, 90)),
                            "p_runs": {str(t): float((r >= t).mean()) for t in TOP_THRESH},
                            "p_duck": float((bo[:, i] & (r == 0)).mean()),
                            "balls_mean": float(bb[:, i].mean()), "fours_mean": float(b4[:, i].mean()),
                            "sixes_mean": float(b6[:, i].mean()), "p_out": float(bo[:, i].mean()),
                            "p_top_bat": float(topshare[:, i].mean())}
        # bowling: this team's bowlers appear in the *other* side's innings
        other = "B" if side == "A" else "A"
        oinns = [p[other] for p in parts]
        ids = oinns[0]["bowl_ids"]
        wbb = np.concatenate([i["bowl_balls"] for i in oinns])
        wrr = np.concatenate([i["bowl_runs"] for i in oinns])
        www = np.concatenate([i["bowl_wkts"] for i in oinns])
        # top bowler: most wickets, tie-break fewest runs
        key = www * 1000 - wrr
        tb = key == key.max(1, keepdims=True)
        tshare = tb / tb.sum(1, keepdims=True)
        for j, pid in enumerate(ids):
            d = players.setdefault(pid, {"bat_pos": None})
            w = www[:, j]
            d.update({"overs_mean": float(wbb[:, j].mean() / 6), "wkts_mean": float(w.mean()),
                      "p_wkts": {str(t): float((w >= t).mean()) for t in (1, 2, 3, 4, 5)},
                      "conceded_mean": float(wrr[:, j].mean()),
                      "econ": float(wrr[:, j].sum() / max(wbb[:, j].sum(), 1) * 6),
                      "p_top_bowl": float(tshare[:, j].mean())})
        tm["players"] = players
        out[side] = tm
    out["margin_mean_A"] = float(out["A"]["total_mean"] - out["B"]["total_mean"])
    return out
