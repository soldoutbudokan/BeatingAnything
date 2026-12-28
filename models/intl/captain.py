"""Who bowls the next over: a captain's choice among his bowlers, fitted on every over of past matches.

A plan says how many overs a man usually bowls and when. On the day the captain goes by more than that: a bowler taken for 15 comes off, one with
two wickets stays on, a spell ends, two overs of the best man are kept for the end, a spinner does not bowl the last of them, and an off-spinner comes
on for two left-handers. So on a good day a man bowls more, and his wickets are more spread out than a fixed list of overs would have them.

At the start of an over every man of the plan but the last over's bowler (in ODIs: who has overs left, and leaves enough men to finish the
innings) is a candidate. Each has a score, a weighted sum of facts known at that moment (`terms`); his chance is exp(score) over the sum of the
candidates'. The weights are fitted by maximum likelihood with a small ridge on matches before a cut-off (`fit`), the recent ones counting more, and go into
sim_params.captain by name. docs/models/cricket/sim.js (`nextBowler`) works out the same facts and draws the bowler.

    from models.intl import captain
    t = captain.table("odi")                       # every choice since 2004 with the facts known then
    captain.fit(t, "2019-01-01")                   # {term: weight}
"""
# %% imports
import json

import numba as nb
import numpy as np
import pandas as pd

from models.intl import workload
from models.intl.config import BOWLER_WICKETS, FORMATS, OTHER_WICKETS

FIRST = {"odi": "2004-01-01", "test": "2008-01-01"}
HALF_LIFE = {"odi": 2.0, "test": 4.0}          # years; chosen on the overs of 2015 to 2018
RIDGE = 1.0
BLOCK = 20_000                                  # choices worked on at a time
MOST = workload.MEN                            # men in a plan
PHASES = {"odi": (10, 40), "test": (20, 55)}   # overs at which the second and third phases start (Tests: of the ball's age)
WHOLE = {"odi": np.array([10.0, 30.0, 10.0]), "test": np.full(3, 1 / 3)}      # what his shares of the phases make in all: overs, or a share
FACTS = ["man", "sh", "sh0", "sh2", "tot", "used", "gap", "L", "wk", "conc", "lw", "lc", "spin", "o", "inn", "rr", "wt", "fell", "clock", "turn", "lefts"]
TURN = {"OB": 1, "SLW": 1, "LB": 2, "SLA": 2}   # 1: turns in to a right-hander, 2: away from him; 0 for pace and unknown spin
STAGES = {"odi": (0, 10, 15, 30, 40, 45, 48), "test": (0, 5, 10, 20, 35, 55)}   # how much a spinner is wanted, by the over (Tests: the ball's age)
# How many overs a man has bowled counts in steps of its own at every stage of an innings, and no straight line follows them. In ODIs a man of the last
# overs comes off after five and waits with three or four in hand. {from this over on: the numbers of overs bowled that make a difference}
STEPS = {"odi": {8: (3, 4, 5, 6), 15: (3, 4, 5, 6, 7), 20: (3, 4, 5, 6, 7), 25: (3, 4, 5, 6, 7, 8), 30: (3, 4, 5, 6, 7, 8), 35: (4, 5, 6, 7, 8, 9), 40: (4, 5, 6, 7, 8, 9), 45: (6, 7, 8, 9)},
         "test": {10: (1, 3, 5, 7, 10), 20: (3, 5, 7, 10, 14, 18), 35: (5, 7, 10, 14, 18, 24), 55: (7, 10, 14, 18, 24), 80: (10, 14, 18, 24), 100: (10, 14, 18, 24)}}
RESTS = (5, 7, 10, 14, 18, 23, 31, 46)                    # Tests: overs since a man's last that make a difference: he comes back after an hour, not after ten overs
DAY = {2: 5, 20: 26, 30: 40, 40: 60}                      # overs of a match's first day at which a man gets his first one more or less often (the last before lunch)
FEW, MAIN = {15: (1, 3, 5), 25: (1, 3, 5), 35: (1, 3, 5)}, 7.0      # ODIs: the same for men who bowl fewer than MAIN overs as a rule, the more so the fewer


# %% the facts at the start of an over
@nb.njit(cache=True)
def _facts(over, inn, runs, conc, wk, falls, clock, lefts, bowler, first, last, share, spin, turn, men, cap, of, phases, start, out, size, pick, row):
    """Walks every innings (rows first[k]..last[k] of the over table) and writes one row of facts per candidate. cap: overs a man may bowl of
    the `of` in an innings, 0 for no limit. Returns (rows, choices)."""
    n = c = 0
    for k in range(len(first)):
        a, z, m = first[k], last[k], men[k]
        used, seen, spell, w, r, lw, lc = np.zeros(m), np.zeros(m), np.zeros(m), np.zeros(m), np.zeros(m), np.zeros(m), np.zeros(m)
        seen[:] = -99.0
        score = down = fell = 0.0
        prev = -1
        for i in range(a, z):
            o, j = over[i], bowler[i]
            age = o % 80 if cap == 0 else o
            ph = 0 if age < phases[0] else (1 if age < phases[1] else 2)
            if o >= start and j >= 0 and j != prev:
                n0, at = n, -1
                for q in range(m):
                    if q == prev or (cap and (used[q] >= cap or not _enough(used, q, cap, of - o - 1))):
                        if q == j:
                            at = -2
                        continue
                    if q == j:
                        at = n - n0
                    new = seen[q] < 0
                    x = out[n]
                    x[0], x[1], x[2], x[3] = q, share[k, q, ph], share[k, q, 0], share[k, q, 2]
                    x[4], x[5], x[6], x[7] = share[k, q, 3], used[q], 99.0 if new else o - seen[q], spell[q]
                    x[8], x[9], x[10], x[11], x[12] = w[q], r[q], lw[q], lc[q], spin[k, q]
                    x[13], x[14], x[15], x[16], x[17], x[18] = o, inn[i], score / max(o, 1), down, fell, clock[i]
                    x[19], x[20] = turn[k, q], lefts[i]
                    n += 1
                if at >= 0:
                    size[c], pick[c], row[c] = n - n0, at, i
                    c += 1
                else:
                    n = n0
            if j >= 0:
                spell[j] = spell[j] + 1 if o - seen[j] == 2 else 1
                used[j] += 1
                seen[j], lw[j], lc[j] = o, wk[i], conc[i]
                w[j] += wk[i]
                r[j] += conc[i]
            fell = falls[i]
            down += falls[i]
            score += runs[i]
            prev = j
    return n, c


@nb.njit(cache=True)
def _enough(used, j, cap, left):
    """Can the men finish an innings with `left` overs to come after j's, nobody bowling two in a row or more than his cap?"""
    s = 0.0
    for k in range(len(used)):
        rest = cap - used[k] - (1 if k == j else 0)
        s += min(rest, left // 2 if k == j else (left + 1) // 2)
    return s >= left


def usual(key, factors=None):
    """{(match, side): {man: [three phases' usual overs a match (ODIs) or share of the overs (Tests)]}} as known before each match."""
    d = workload.table(key, FIRST[key])
    w = workload.weights(d)
    if key == "test":
        from models.intl import plans
        w = plans.weights(d, factors)
    out = {}
    for i, t, p, v in zip(d["match_id"], d["side"], d["player"], w):
        out.setdefault((i, t), {})[p] = v
    return out


def overs(key):
    """One row an over since FIRST: who bowled it, what it cost him and the side, his wickets, all that fell, the overs of the match before it,
    and how many of the two batters were left-handed when it began."""
    proc = FORMATS[key].proc
    cols = ["match_id", "date", "inn", "over", "bowl_team", "bowler", "batter", "non_striker", "legal", "runs_total", "cls", "wicket_kind"] + (["whole"] if key == "odi" else ["m_legal_before"])
    left = pd.read_parquet(proc / "styles.parquet")["bat_hand"].eq("L").to_dict()
    f = pd.read_parquet(proc / "frame.parquet", columns=cols)
    f = f[(f["date"] >= FIRST[key]) & (f["whole"] if key == "odi" else True)]
    c, kind = f["cls"].astype(str), f["wicket_kind"].astype(str)
    f = f.assign(match_id=f["match_id"].astype(str), wk=kind.isin(BOWLER_WICKETS), falls=kind.isin(BOWLER_WICKETS | OTHER_WICKETS), conc=f["runs_total"].where(~c.eq("byes"), 0), clock=f["m_legal_before"] / 6.0 if key == "test" else 0.0)
    g = f.groupby(["match_id", "inn", "over"], sort=False)
    v = g.agg(date=("date", "first"), side=("bowl_team", "first"), bowler=("bowler", "first"), runs=("runs_total", "sum"), conc=("conc", "sum"),
              wk=("wk", "sum"), falls=("falls", "sum"), clock=("clock", "first"), striker=("batter", "first"), partner=("non_striker", "first")).reset_index()
    v["lefts"] = v.pop("striker").map(left).eq(True).astype(int) + v.pop("partner").map(left).eq(True).astype(int)
    v["side"] = v["side"].astype(str)
    return v[v["inn"] <= (2 if key == "odi" else 4)].sort_values(["date", "match_id", "inn", "over"]).reset_index(drop=True)


def table(key, factors=None, use=None, ov=None):
    """Every choice of a bowler with the facts of each candidate: {X: facts (rows, FACTS), size, pick: the row taken, date, match}."""
    use, ov = usual(key, factors) if use is None else use, overs(key) if ov is None else ov
    return choices(key, use, ov, pd.read_parquet(FORMATS[key].proc / "styles.parquet"), lambda q: workload.attack(q, key), FORMATS[key].max_bowler_overs, 50, PHASES[key], WHOLE[key])


def choices(key, use, ov, styles, attack, cap, of, phases, whole):
    """`table` for any kind of cricket. use: {(match, side): {man: his usual overs by phase}}; ov: one row an over; attack(the usual overs of a
    side): its bowlers in order; cap, of: overs a man may bowl of those in an innings; phases: the overs at which the second and third start;
    whole: what his shares of the phases make in all."""
    spins, turns = styles["bowl_group"].eq("spin").to_dict(), styles["bowl_subtype"].map(TURN).fillna(0).to_dict()
    ov = ov[[(i, t) in use for i, t in zip(ov["match_id"], ov["side"])]].reset_index(drop=True)
    new = (ov["match_id"] != ov["match_id"].shift()) | (ov["inn"] != ov["inn"].shift())
    first = np.flatnonzero(new.to_numpy())
    last = np.r_[first[1:], len(ov)]
    share, spin, turn = np.zeros((len(first), MOST, 4)), np.zeros((len(first), MOST)), np.zeros((len(first), MOST))
    men, bowler = np.zeros(len(first), np.int64), np.full(len(ov), -1)
    names, who = ov[["match_id", "side"]].to_numpy(), ov["bowler"].to_numpy()
    for k, (a, z) in enumerate(zip(first, last)):
        q = use[tuple(names[a])]
        ids = attack(q)
        men[k] = len(ids)
        if not ids:
            continue
        S = np.array([q[p] for p in ids], float)
        share[k, :len(ids), :3] = S / np.maximum(S.sum(0), 1e-9)
        share[k, :len(ids), 3] = share[k, :len(ids), :3] @ whole
        spin[k, :len(ids)] = [bool(spins.get(p, False)) for p in ids]
        turn[k, :len(ids)] = [turns.get(p, 0) for p in ids]
        at = {p: i for i, p in enumerate(ids)}
        bowler[a:z] = [at.get(p, -1) for p in who[a:z]]
    col = lambda c: ov[c].to_numpy(float)
    out, size, pick, row = np.zeros((len(ov) * MOST, len(FACTS))), np.zeros(len(ov), np.int64), np.zeros(len(ov), np.int64), np.zeros(len(ov), np.int64)
    n, c = _facts(ov["over"].to_numpy(np.int64), col("inn"), col("runs"), col("conc"), col("wk"), col("falls"), col("clock"), col("lefts"), bowler, first, last,
                  share, spin, turn, men, cap, of, np.array(phases), 0, out, size, pick, row)
    size, row = size[:c], row[:c]
    return dict(key=key, X=out[:n], size=size, start=np.r_[0, np.cumsum(size)[:-1]], pick=pick[:c], date=ov["date"].to_numpy()[row], match=ov["match_id"].to_numpy()[row])


# %% what he goes by
def terms(key, X):
    """({name: column}) of the score, from rows of FACTS; sim.js `captainScore` mirrors it. `cont` is staying on at one end, `back` bowling
    again after a rest, `new` a first over. sh, sh0, sh2 are a man's shares of the usual overs in this phase, the first and the last."""
    f = {n: X[:, i] for i, n in enumerate(FACTS)}
    o, sh0, sh2, tot, used, gap, L, wk, lw, lc = (f[n] for n in ("o", "sh0", "sh2", "tot", "used", "gap", "L", "wk", "lw", "lc"))
    spin, new, lsh = f["spin"] > 0, used == 0, np.log(f["sh"] + 0.01)
    dear = np.where(new, 0.0, f["conc"] - used * f["rr"])            # runs he has cost above the innings' rate
    out = {}

    def put(name, when, x=1.0):
        out[name] = np.where(when, x, 0.0)

    def steps(name, table, when=True, x=1.0):
        for a, b in zip(table, [*table][1:] + [1000]):
            for k in table[a]:
                put(f"{name}{k}_{a}", (o >= a) & (o < b) & (used >= k) & when, x)
    if key == "odi":
        ph, cont = np.where(o < 10, 0, np.where(o < 40, 1, 2)), gap == 2
        back = ~new & ~cont
        for p in range(3):
            put(f"share{p}", ph == p, lsh)
        late, usual = (o - 10) / 40, np.log(np.clip(tot, 0.1, 10.0))
        put("left", True, (np.minimum(tot, 10.0) - used) / (50 - o) * 5)
        for p in range(3):
            put(f"cont{p}", cont & (ph == p))
            put(f"back{p}", back & (ph == p))
        for k in range(2, 8):
            put(f"spell{k}", cont & (L >= k))
        few = np.maximum(MAIN - tot, 0.0) / 3
        steps("used", STEPS[key])
        steps("late", STEPS[key], x=sh2)                             # the more so the more of the last overs are his
        steps("few", FEW, x=few)
        for a in range(0, 50, 10):
            put(f"few_{a}", (o >= a) & (o < a + 10), few)
        put("used_share", True, used / (o + 1))
        put("to_come", o >= 20, np.clip(np.minimum(tot, 10.0) - used, -2, 6))
        put("must", (o >= 30) & (o % 2 == 1) & (10 - used > (49 - o) / 2))      # now, or he cannot bowl all he has left
        put("rest_end", back & (o >= 40), sh2)
        put("last_overs", o >= 47, sh2)
        for a, b in ((25, 30), (35, 40), (40, 45), (45, 50)):
            put(f"kept{a}", (o >= a) & (o < b) & ~cont, sh2)
        for a, b in ((30, 35), (35, 40), (40, 45)):                 # the more a quick has bowled, the longer he waits
            put(f"pace_saved{a}", (o >= a) & (o < b) & ~spin, used / 5)
        put("opens", o <= 1, np.log(sh0 + 0.01))
        put("spinner_opens", (o <= 1) & spin, np.log(sh0 + 0.01))
        put("first_change", new & (o < 10), o / 10)
        put("spin_new", new & spin & (o < 10))
        put("spin_new_later", new & spin & (o >= 10))
        put("part_timer", tot < 4, (f["wt"] - o / 8) / 3)
        put("hold_two", (used == 8) & (o >= 35) & (o < 42))         # a man's last two overs wait for the end
        put("two_left", (used == 8) & (o >= 46) & (o < 48))
        put("one_left", (used == 9) & (o >= 48))
        put("spin_stays_late", cont & spin & (o >= 45))
        stage = o
        lo, hi, most, dearest = -20, 30, 4, 20
    else:
        age = o % 80
        ph, ball = np.where(age < 20, 0, np.where(age < 55, 1, 2)), (o >= 80) & (age < 2)        # ball: the overs a new one is due
        cont = (gap == 2) & ~ball
        back = ~new & ~cont
        for p in range(3):
            put(f"share{p}", ph == p, lsh)
        for p in range(3):
            put(f"cont{p}", cont & (ph == p))
            put(f"back{p}", back & (ph == p))
        for k in (2, 3, 4, 5, 6, 7):
            put(f"pace_spell{k}", cont & ~spin & (L >= k))
        for p in range(3):
            put(f"spin_cont{p}", cont & spin & (ph == p))
        for k in (2, 4, 6, 11):
            put(f"spin_spell{k}", cont & spin & (L >= k))
        put("rest", back, np.log(np.minimum(gap, 60) / 10))
        put("spin_rest", back & spin, np.log(np.minimum(gap, 60) / 10))
        for k in RESTS:
            put(f"pace_rest{k}", back & ~spin & (gap >= k))
            put(f"spin_rest{k}", back & spin & (gap >= k))
        put("other_end", back & (gap == 3))
        put("spin_other_end", back & spin & (gap == 3))
        late, usual = np.log((o + 1) / 20), np.log(np.maximum(tot, 0.002))
        put("spin_new", new & spin)
        put("spin_new_late", new & spin, late)
        put("ball_stays", ball & (gap == 2))
        put("ball_spin", ball & spin)
        put("ball_fresh", ball & (gap == 2) & ~spin & (L <= 1))      # a new ball goes to a man who has just come on, not to one in a long spell
        put("ball_tired", ball & (gap == 2) & ~spin & (L >= 3))
        put("ball_opener", ball, sh0)                                 # and to the men who had the first one
        put("ball_opener_log", ball, np.log(sh0 + 0.01))
        put("ball_waits", (o >= 60) & (age >= 70) & ~spin, sh0)       # they rest in the last overs before it
        steps("pace_used", STEPS[key], ~spin)
        steps("spin_used", STEPS[key], spin)
        steps("opener_used", STEPS[key], ~spin, sh0)
        for a, b in DAY.items():
            put(f"day_new{a}", new & (f["inn"] == 1) & (o >= a) & (o < b))
        put("hit_back", back, np.minimum(lc, 16) / 10)                # runs off the last over of his last spell
        put("opens", o <= 1, np.log(sh0 + 0.01))
        put("opens_spin", (o <= 1) & spin)
        put("load", True, used / (o + 1) - tot)
        put("load_later", o >= 20, used / (o + 1) - tot)
        put("load0", age < 20, used / (o + 1) - tot)
        put("load1", (age >= 20) & (age < 55), used / (o + 1) - tot)
        put("used", True, np.minimum(used, 40) / 10)
        put("spin_fourth", spin & (f["inn"] == 4))
        put("spin_cont_fourth", cont & spin & (f["inn"] == 4))
        put("spin_wear", spin, f["clock"] / 450)
        stage = age
        lo, hi, most, dearest = -40, 40, 6, 16
    for a, b in zip(STAGES[key], STAGES[key][1:] + (80,)):
        put(f"spin_from{a}", spin & (stage >= a) & (stage < b))
    into, away, lefts = f["turn"] == 1, f["turn"] == 2, f["lefts"]
    put("off", into)
    for k in (1, 2):                                                  # left-handers at the crease
        put(f"off_left{k}", into & (lefts == k))
        put(f"leg_left{k}", away & (lefts == k))
    put("opens_usual", o <= 1, usual)
    put("new_late", new, late)
    put("share_new", new, lsh)
    put("share_new_late", new, lsh * late)
    for name, when in (("new", new), ("cont", cont), ("back", back)):    # what he usually bowls in all: for each it counts differently
        put(f"usual_{name}", when, usual)
        put(f"usual_{name}_late", when, usual * late)
    put("wickets_cont", cont, np.minimum(wk, most))
    put("wickets_back", back, np.minimum(wk, most))
    put("struck", cont, np.minimum(lw, 2))                           # wickets in his last over
    put("dear_cont", cont, np.clip(dear, lo, hi) / 10)
    put("dear_back", back, np.clip(dear, lo, hi) / 10)
    put("hit", cont, np.minimum(lc, dearest) / 10)                   # runs off his last over
    put("fell_cont", cont & (f["fell"] > 0))                         # a wicket in the over before this one, at the other end
    put("fell_new", new & (f["fell"] > 0))
    return out


# %% the fit
def _chances(t, X, b):
    """(chance of every candidate, minus log likelihood of every choice)"""
    u = X @ b
    m = np.maximum.reduceat(u, t["start"])
    g = np.repeat(np.arange(len(t["size"])), t["size"])
    e = np.exp(u - m[g])
    s = np.add.reduceat(e, t["start"])
    return e / s[g], np.log(s) + m - u[t["start"] + t["pick"]]


def fit_terms(t, X, w, ridge=RIDGE, rounds=30):
    """Newton's method for the weights b of the columns of X, with a weight w for every choice. Returns (b, standard errors)."""
    n, b = X.shape[1], np.zeros(X.shape[1])
    loss = lambda b: float(w @ _chances(t, X, b)[1] + 0.5 * ridge * b @ b)
    now = loss(b)
    for _ in range(rounds):
        p, _ = _chances(t, X, b)
        G, H = ridge * b, ridge * np.eye(n)
        for i in range(0, len(t["size"]), BLOCK):
            j = slice(i, i + BLOCK)
            a = t["start"][j] - t["start"][i]
            r = slice(t["start"][i], t["start"][i] + t["size"][j].sum())
            x, q, wg = X[r].astype(float), p[r], np.repeat(w[j], t["size"][j])
            mu, y = np.add.reduceat(x * q[:, None], a, axis=0), q.copy()
            y[a + t["pick"][j]] -= 1.0
            G += x.T @ (wg * y)
            H += x.T @ (x * (wg * q)[:, None]) - mu.T @ (mu * w[j][:, None])
        d, a = np.linalg.solve(H, G), 1.0
        while (new := loss(b - a * d)) > now and a > 1e-3:
            a /= 2
        b, now = b - a * d, min(new, now)
        if G @ d < 1e-4:
            break
    return b, np.sqrt(np.diag(np.linalg.inv(H)))


def fit(t, before, half_life=None, terms=terms, each=1.0, ridge=RIDGE):
    """{term: weight} from the matches of a table before a date, a match counting half as much for every half-life it lies back. each: a further
    weight for every choice."""
    before = np.datetime64(pd.Timestamp(before))
    age = (before - t["date"]).astype("timedelta64[D]").astype(float) / 365.25
    w = np.where(age > 0, 0.5 ** (np.maximum(age, 0.0) / (half_life or HALF_LIFE[t["key"]])), 0.0) * each
    t, w = recent(t, w)
    names, X = columns(t, terms)
    b, _ = fit_terms(t, X, w, ridge)
    return {n: round(float(v), 4) for n, v in zip(names, b)}


def recent(t, w, least=0.01):
    """The choices that still count: (table, weights)."""
    keep = w > least * w.max()
    size = t["size"][keep]
    return {**t, "X": t["X"][np.repeat(keep, t["size"])], "size": size, "start": np.r_[0, np.cumsum(size)[:-1]], **{k: t[k][keep] for k in ("pick", "date", "match") if k in t}}, w[keep]


def columns(t, terms=terms):
    """(names of the terms, their columns for every candidate in single precision)."""
    out, names = None, None
    ends = np.r_[t["start"], len(t["X"])]
    for i in range(0, len(t["size"]), BLOCK):
        r = slice(ends[i], ends[min(i + BLOCK, len(t["size"]))])
        x = terms(t["key"], t["X"][r])
        if out is None:
            names, out = list(x), np.empty((len(t["X"]), len(x)), np.float32)
        for k, v in enumerate(x.values()):
            out[r, k] = v
    return names, out


def weights(key, before):
    """sim_params.captain: fitted on the format's matches before a date, each with the usual overs known before it."""
    factors = None
    if key == "test":
        from models.intl import plans
        factors = plans.spin_factors(plans.table(), before)
    return fit(table(key, factors), before)


def score(t, weights, since, until, terms=terms):
    """Minus log likelihood of every choice in [since, until), and its match."""
    names, X = columns(t, terms)
    _, ll = _chances(t, X, np.array([weights[n] for n in names]))
    k = (t["date"] >= np.datetime64(pd.Timestamp(since))) & (t["date"] < np.datetime64(pd.Timestamp(until)))
    return ll[k], t["match"][k]
