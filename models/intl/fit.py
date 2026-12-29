"""Joint penalised multinomial logit for Test and ODI deliveries.

Same machinery as the T20 model (models/ipl/fit.py: sparse design, numba kernels, L-BFGS, ridge penalties,
random-walk season terms), with the blocks an international format needs: host-country environment, home
advantage, team-level priors, the other format's record, and for Tests the state of a five-day match
(ball age, pitch wear, lead, target, time left, spell length).
"""
# %% imports
import json
import sys
import time

import numpy as np
import pandas as pd
import scipy.sparse as sp

from models.intl import records
from models.intl.config import (AGE_LABELS, AHEAD, CLASSES, FORMATS, FULL_MEMBERS, K, LEAD3_EDGES, MO_EDGES, NEED4_EDGES, PAST, REF, REGION, REM4_EDGES,
                                ROLES_BAT, ROLES_BOWL, RR4_EDGES, RRR_EDGES, SENIOR, SETUP_LEAD, SETUP_LEFT, SPELL_EDGES, STATIC, SUBTYPES, TOSS_OVERS,
                                TYPES6)
from models.intl.records import PREFIX, SOURCES
from models.ipl.crease import FARM, PAIR, pair_group, pair_rows
from models.ipl.fit import FREE, Design, Fitter, predict_eta, probs_from_eta, weights  # noqa: F401  (re-exported)

KM = K - 1
# block -> columns per label of a random-walk block. ha_y (home edge by year), ts_* (team x year) exist only when
# their penalty keys are given (rw_ha, ts)
RW_BLOCKS = {"cs": 1, "cs_ph": 2, "cs_spin": 1, "gs": 1, "gs_ph": 2, "gs_spin": 1, "gs_ov": 10, "ha_y": 2, "ts_bat": 1, "ts_bowl": 1}
RW_LAM = {"cs": "rw", "cs_ph": "rw", "cs_spin": "rw", "ha_y": "rw_ha", "ts_bat": "rw_ts", "ts_bowl": "rw_ts"}   # walk penalty per block
RW_GROUPED = ("cs", "ts_")   # labels 'group|time': the walk stays inside a group
HUBER = {"cs": "huber_cs", "cs_spin": "huber_cs", "ts_bat": "huber_ts", "ts_bowl": "huber_ts"}   # knee of a Huber walk
XF_LEVELS = 4
# swings shared by a match, a side's batting in it, one innings, one man's batting in an innings, or his bowling: block -> penalty key.
# They exist in the fit alone: a forecast has none (the simulator draws them). Without them the fit takes the balls of an innings as
# independent, and trusts whole sides' averages and every man's record far too much. re_late: the last two innings of a Test have swings of
# their own size, wider and with wickets tied to runs (a pitch that breaks up, a side that bats for a draw); re_inn then has the first two.
# re_stage, re_short and re_spell pass: a new one for every lam['stage_overs'] overs of an innings (re_lstage: of a Test's last two), for every
# lam['short_overs'] overs, and for every spell of a bowler
RANDOM = {"re_match": "rm", "re_fmatch": "rfm", "re_side": "rs", "re_inn": "ri", "re_finn": "rfi", "re_late": "rl", "re_stage": "rst", "re_lstage": "rls", "re_short": "rsh", "re_bat": "rbat",
          "re_bowl": "rbowl", "re_spell": "rsp"}
WHO = {"re_match": ("match_id",), "re_fmatch": ("match_id",), "re_side": ("match_id", "bat_team"), "re_inn": ("match_id", "inn"), "re_finn": ("match_id", "inn"), "re_late": ("match_id", "inn"),
       "re_stage": ("match_id", "inn"), "re_lstage": ("match_id", "inn"), "re_short": ("match_id", "inn"),
       "re_bat": ("match_id", "inn", "batter"), "re_bowl": ("match_id", "inn", "bowler"), "re_spell": ("match_id", "inn", "bowler")}
LATE = 3        # the first innings of the late ones
SPELL_GAP = 3   # a bowler who last bowled more overs ago than this begins another spell (bowling on from the other end is one or three)
DISMISSED = [FREE.index(CLASSES.index(c)) for c in ("wicket", "runout")]
EXTRAS = [FREE.index(CLASSES.index(c)) for c in ("wide", "noball", "byes")]
OF = {"wkt_": DISMISSED, "ext_": EXTRAS}   # classes with a ridge of their own: a multiple of the block's (or, in wkt_walk_, of its walk's)
LOW_ORDER = 3   # first role of the lower order: eight, nine and the tail share their experience terms
BREAKS = STATIC / "breaks_test.json"


# %% design


def indices(f):
    players_bat = np.sort(f["batter"].unique())
    players_bowl = np.sort(f["bowler"].unique())
    venues = sorted(f["venue"].astype(str).unique())
    comps = sorted(f["country"].astype(str).unique())
    comp_seasons = sorted(f["comp_season"].astype(str).unique())
    years = sorted(f["year"].astype(str).unique())
    teams = sorted(set(f["bat_team"].astype(str).unique()) | set(f["bowl_team"].astype(str).unique()))
    return dict(bat=players_bat, bowl=players_bowl, venues=venues, comps=comps, comp_seasons=comp_seasons, years=years,
                teams=teams)


def step_defs(path=None):
    """Step terms declared in the breaks file (models/intl/static/breaks_test.json), by hypothesis id. A scope
    'team: X batting|bowling' gives a team step (one column, on that side's balls from the date); 'host: X' a host
    step (two columns: all balls and spin balls in that country from the date). Anything else is not a step."""
    out = {}
    for h in json.loads((path or BREAKS).read_text())["hypotheses"]:
        sc = h.get("scope", "")
        if sc.startswith("team:") and sc.split()[-1] in ("batting", "bowling"):
            out[h["id"]] = dict(kind="bat" if sc.split()[-1] == "batting" else "bowl", who=sc[5:].rsplit(" ", 1)[0].strip(),
                                date=h["date"], name=h["name"])
        elif sc.startswith("host:") and "(" not in sc:
            out[h["id"]] = dict(kind="host", who=sc[5:].strip(), date=h["date"], name=h["name"])
    return out


def steps_on(lam):
    """Step ids switched on in a penalty dict: key 'step_<id>' (its value is the step's ridge penalty)."""
    return sorted(k[5:] for k in lam if k.startswith("step_"))


def fit_idx(f, lam, ref, idx=None):
    """Label index of a fit. With the player-recent blocks on it also carries the date their window starts
    (lam['recent_yrs'] years before the fit's reference date), so held-out rows and ratings see the same window."""
    idx = dict(idx or indices(f))
    if "bat_recent" in lam or "bowl_recent" in lam:
        idx["recent_from"] = str((pd.Timestamp(ref) - pd.Timedelta(days=round(365.25 * lam.get("recent_yrs", 3.0)))).date())
    if "fade" in lam:
        idx.update(past_idx(f, ref))
    for name, key in RANDOM.items():
        if key in lam:
            idx[name] = sorted(set(random_labels(f, name, lam)) - {""})
    return idx


def past_labels(f, name, idx):
    """Whose year each delivery of the fit belongs to, 'man|01' in the last twelve months before its end; '' after the end."""
    days = (pd.Timestamp(idx["fit_end"]) - f["date"]).dt.days
    year = (days.clip(lower=0) // 365.25 + 1).astype(int).astype(str).str.zfill(2)
    return (f["batter" if PAST[name] == "bat" else "bowler"].astype(str) + "|" + year).where(days >= 0, "")


def past_idx(f, end):
    """What `put_years` needs to know of a fit on the deliveries f, up to the day `end`."""
    idx = {"fit_end": str(pd.Timestamp(end).date())}
    return {**idx, **{name: sorted(set(past_labels(f, name, idx)) - {""}) for name in PAST}}


def put_years(D, put, f, idx, fade, row):
    """Adds the years of men who change (config.PAST) to a design: each delivery of the fit has its man's row for that year, and one after its
    end what is left of his last year. row: {"bat": the batter's row in that block, "bowl": the bowler's}, -1 for a man without one."""
    for name, of in PAST.items():
        D.add(name, idx[name], of)
        was = past_labels(f, name, idx)
        put(name, was.map({x: i for i, x in enumerate(idx[name])}).fillna(-1).to_numpy())
        man, _, last, left = careers(D.blocks, name, fade)
        his = np.full(len(D.blocks[of][1]), -1)
        his[man[last]] = np.flatnonzero(last)
        at = np.where((was == "").to_numpy() & (row[of] >= 0), his[row[of]], -1)
        put(name, at, v=left[at])


def careers(blocks, name, fade):
    """The years of men (config.PAST) as chains, each man's last year first and then back in time: (his row in the block they go with, the year,
    whether it is his last, how much of the year after it is left in it, or, of his last year, in the matches to come)."""
    who, year = zip(*(x.rsplit("|", 1) for x in blocks[name][1]))
    man, year = pd.Index(np.asarray(blocks[PAST[name]][1]).astype(str)).get_indexer(who), np.array(year, float)
    last = np.r_[True, man[1:] != man[:-1]]
    return man, year, last, np.exp(-np.where(last, year - 0.5 + AHEAD, year - np.r_[0.0, year[:-1]]) / fade)     # a year stands for its middle


def random_labels(f, name, lam=()):
    """Which match, side in a match, innings, man's innings, stage or spell each delivery belongs to; '' for none (see re_late above)."""
    first, *more = WHO[name]
    m = f[first].astype(str)
    for c in more:
        m = m + "|" + f[c].astype(str)
    if name in ("re_stage", "re_lstage", "re_short"):
        m = m + "|" + (f["over"].astype(int) // lam["short_overs" if name == "re_short" else "stage_overs"]).astype(str)
    elif name == "re_spell":
        m = m + "|" + pd.Series(spells(m, f["over"]), index=m.index).astype(str)
    if name in ("re_late", "re_lstage"):
        m = m.where(f["inn"] >= LATE, "")
    elif name == "re_inn" and "rl" in lam or name == "re_stage" and "rls" in lam:
        m = m.where(f["inn"] < LATE, "")
    if name in ("re_match", "re_fmatch") and "rfm" in lam or name in ("re_inn", "re_finn") and "rfi" in lam:       # T20s: the matches of a franchise
        m = m.where(f["franchise"].to_numpy().astype(bool) == (name in ("re_fmatch", "re_finn")), "")              # league swing by sizes of their own
    return m


def spells(who, over):
    """Which of his spells in the innings each delivery belongs to, from 0. who: a bowler's innings; over: the over."""
    q = pd.DataFrame({"who": np.asarray(who), "over": np.asarray(over, int)})
    u = q.drop_duplicates().sort_values(["who", "over"], kind="stable")
    u["n"] = (u.groupby("who", sort=False)["over"].diff() > SPELL_GAP).groupby(u["who"], sort=False).cumsum().astype(int)
    return q.merge(u, how="left", on=["who", "over"])["n"].to_numpy()


def own_conditions(side, country):
    """1.0 where a side is in its own kind of conditions, else 0.0: Asia for an Asian side, anywhere else for the others."""
    asia = lambda c: c.astype(str).map({t: r == "asia" for t, r in REGION.items()}).fillna(False).to_numpy().astype(bool)
    return (asia(side) == asia(country)).astype(np.float32)


def own_edge(f):
    """+1.0 on a delivery where only the batting side is in its own kind of conditions, -1.0 where only the bowling side is."""
    return own_conditions(f["bat_team"], f["country"]) - own_conditions(f["bowl_team"], f["country"])


SINCE_EDGES, SINCE_END = [0, 1, 4, 12, 30], 60      # deliveries since the last wicket: the first of each row, and where the effect ends
MARKS = [10, 30, 45, 50, 60, 80, 90, 95, 98, 100, 105, 110, 120, 145, 150, 160, 195, 200, 210]      # a batter's own score: the first of each row
RULES = ["first15", "fielding_pp", "batting_pp", "batting_pp_four_out", "middle_five_out", "death_four_out"]


def old_rules(f):
    """Which of ODI cricket's past field restrictions a delivery was bowled under, as a row of RULES, or -1 where today's hold (since 5
    July 2015: two men outside the circle in overs 1-10, four in 11-40, five in 41-50). Before 7 July 2005 the first fifteen overs were
    restricted; then, until 30 October 2012, five men stood outside but in the powerplays the fielding side called and, from October
    2008, the batting side; and until July 2015 four men to the end, with a batting powerplay by the fortieth over."""
    d, o, pp = pd.to_datetime(f["date"]).to_numpy(), f["over"].to_numpy(), f["pp_type"].to_numpy()
    before = lambda day: d < np.datetime64(day)
    return np.select([o < 10, before("2005-07-07") & (o < 15), pp == 3, (pp == 2) & before("2012-10-30"), pp == 2,
                      before("2012-10-30") & (o < 40), ~before("2012-10-30") & before("2015-07-05") & (o >= 40)],
                     [-1, 0, 1, 2, 3, 4, 5], -1).astype(np.int64)


def team_year_index(f, idx, team_col):
    """Row index into a team x year block (labels 'team|year', teams then years): the row's year, or the team's
    latest label year before it when the row's year has no label (never happens in sample)."""
    ny = len(idx["years"])
    ti = f[team_col].astype(str).map({t: i for i, t in enumerate(idx["teams"])}).fillna(-1).to_numpy().astype(np.int64)
    yi = f["year"].astype(str).map({y: i for i, y in enumerate(idx["years"])}).fillna(ny - 1).to_numpy().astype(np.int64)
    return np.where(ti >= 0, ti * ny + yi, -1)


def build_design(f, idx, fmt, lam):
    """Design registry and CSR matrix for frame f. Optional blocks are on when their penalty key is in lam."""
    D = Design()
    n = len(f)
    ar = np.arange(n, dtype=np.int64)
    rows, cols, vals = [], [], []

    def put(name, ix, mask=None, v=None):
        o = D.off(name)
        ix = np.asarray(ix, dtype=np.int64)
        ok = ix >= 0 if mask is None else (mask & (ix >= 0))
        rows.append(ar[ok])
        cols.append(o + ix[ok])
        vals.append(np.ones(int(ok.sum()), np.float32) if v is None else np.asarray(v, np.float32)[ok])

    def cat(col, labels):
        return f[col].astype(str).map({c: i for i, c in enumerate(labels)}).fillna(-1).to_numpy().astype(np.int64)

    ni, nb = fmt.n_inn, fmt.n_ovb
    inn = f["inn"].to_numpy().astype(np.int64) - 1
    ovb = f["ovb"].to_numpy().astype(np.int64)
    ph = f["phase"].to_numpy().astype(np.int64)
    wk = f["wk_b"].to_numpy().astype(np.int64)
    bfb = f["bf_b"].to_numpy().astype(np.int64)
    spin = f["bowl_spin"].to_numpy().astype(bool)
    lhb = (f["bat_hand"].astype(str) == "L").to_numpy()
    if "lv" in lam:   # an overall level, all but free: with sized priors no other block may have to carry the base rates
        D.add("level", ["all"], "lv")
        put("level", np.zeros(n, np.int64))
    # ---- match situation
    D.add("io", [f"i{i + 1}_o{o}" for i in range(ni) for o in range(nb)], "l0")
    put("io", inn * nb + ovb)
    D.add("ipw", [f"i{i + 1}_p{p}_w{w}" for i in range(ni) for p in range(3) for w in range(10)], "l0")
    put("ipw", inn * 30 + ph * 10 + wk)
    D.add("cell", [f"i{i + 1}_o{o}_w{w}" for i in range(ni) for o in range(nb) for w in range(10)], "cell")
    put("cell", (inn * nb + ovb) * 10 + wk)
    nbf = len(fmt.bf_edges)
    D.add("bf", [f"p{p}_bf{b}" for p in range(3) for b in range(nbf)], "l0")
    put("bf", ph * nbf + bfb)
    if "wk" in lam:    # wickets down by themselves: what the rows of ipw have in common over innings and phases
        D.add("wk", [f"w{w}" for w in range(10)], "wk")
        put("wk", wk)
    if "since" in lam:   # the deliveries after a wicket, to the new man and to the one who stayed
        ns = len(SINCE_EDGES)
        since = f["since_w"].to_numpy().astype(np.int64)
        old = f["bf_before"].to_numpy() > since
        D.add("since", [f"{who}_{b}" for who in ("new", "old") for b in SINCE_EDGES], "since")
        put("since", old * ns + np.searchsorted(SINCE_EDGES, since, side="right") - 1, mask=(since >= 0) & (since < SINCE_END))
    if "pair" in lam:    # who is in with whom, in the lower order: rows of (striker, partner) among recognised, eight, nine, ten, eleven
        pair, farm = pair_rows(pair_group(f["role_bat_row"].to_numpy()), pair_group(f["role_ns_row"].to_numpy()), f["over_had"].to_numpy())
        D.add("pair", [f"{x}_with_{y}" for x in PAIR for y in PAIR], "pair")
        put("pair", pair)
        D.add("farm", [f"{x}_b{b}" for x in FARM for b in range(6)], "farm")
        put("farm", farm)
    if "had" in lam:     # which ball of the over it is
        D.add("had", [f"b{b}" for b in range(6)], "had")
        put("had", f["over_had"].to_numpy())
    if "mark" in lam:    # a man's own score: he plays for fifty and a hundred, and otherwise once he is past them
        D.add("mark", [f"from_{s}" for s in MARKS], "mark")
        put("mark", np.searchsorted(MARKS, f["brun_before"].to_numpy(), side="right") - 1)
    if "fresh" in lam:   # a bowler's first ball of the innings, and the rest of his first over
        done = f["bowl_legal_before"].to_numpy()
        D.add("fresh", ["first_ball", "first_over"], "fresh")
        put("fresh", np.select([done == 0, done < 6], [0, 1], -1))
    if "rbf" in lam:   # how a man starts and settles, by his place in the order
        D.add("rbf", [f"{r}_bf{b}" for r in ROLES_BAT for b in range(nbf)], "rbf")
        put("rbf", f["role_bat_row"].to_numpy().astype(np.int64) * nbf + bfb)
    if fmt.key == "odi":
        nr = len(RRR_EDGES) - 1
        rrr = f["rrr_b"].to_numpy().astype(np.int64)
        D.add("chase", [f"p{p}_rrr{r}" for p in range(3) for r in range(nr)], "l0")
        put("chase", np.where(rrr >= 0, ph * nr + rrr, -1))
        if "ev" in lam:   # deliveries of their own kind: a free hit, and the last ball of a full first innings
            D.add("ev", ["free_hit", "last_ball"], "ev")
            put("ev", np.zeros(n, np.int64), mask=f["free_hit"].to_numpy().astype(bool))
            put("ev", np.ones(n, np.int64), mask=(inn == 0) & (f["legal_before"].to_numpy() == fmt.max_overs * 6 - 1))
        if "chase_w" in lam:   # chase pressure x wickets in hand (1-3, 4-6, 7-10)
            D.add("chase_w", [f"p{p}_rrr{r}_wih{w}" for p in range(3) for r in range(nr) for w in range(3)], "chase_w")
            put("chase_w", np.where(rrr >= 0, (ph * nr + rrr) * 3 + f["wih_b"].to_numpy(), -1))
        if "spin_ov" in lam:   # spin by blocks of five overs: the phases are too wide for it
            D.add("spin_ov", [f"from_{o}" for o in range(0, fmt.max_overs, 5)], "spin_ov")
            put("spin_ov", f["over"].to_numpy().astype(np.int64) // 5, mask=spin)
        if "rules" in lam:     # overs bowled under field restrictions that no longer hold (never simulated)
            D.add("rules", RULES, "rules")
            put("rules", old_rules(f))
    else:
        nm = len(MO_EDGES)
        mo = f["mo_b"].to_numpy().astype(np.int64)
        D.add("mo", [f"mo{k}" for k in range(nm)], "sit")
        put("mo", mo)
        D.add("mo_spin", [f"mo{k}_spin" for k in range(nm)], "sit")
        put("mo_spin", mo, mask=spin)
        wkg = f["wkg"].to_numpy().astype(np.int64)
        nl, nn = len(LEAD3_EDGES) - 1, len(NEED4_EDGES) - 1
        l3 = f["lead3_b"].to_numpy().astype(np.int64)
        D.add("lead3", [f"lead{b}_wk{g}" for b in range(nl) for g in range(3)], "sit")
        put("lead3", np.where(l3 >= 0, l3 * 3 + wkg, -1))
        if "setup" in lam:   # and by the time left: a side about to declare swings, one that is behind with a day to go blocks
            nt = len(SETUP_LEFT) + 1
            at = np.searchsorted(SETUP_LEAD, f["lead_before"].to_numpy(float), side="right") * nt
            at += np.searchsorted(SETUP_LEFT, f["rem_ov"].to_numpy(float), side="right")
            D.add("setup", [f"lead{a}_left{b}" for a in range(len(SETUP_LEAD) + 1) for b in range(nt)], "setup")
            put("setup", np.where(inn == 2, at, -1))
        if "toss" in lam:    # the first innings of a side that was put in, and of one that chose to bat: a captain has seen the pitch
            nt, chose = len(TOSS_OVERS), f["chose"].to_numpy().astype(np.int64)
            D.add("toss", [f"{who}_from_{o}" for who in ("put_in", "chose") for o in TOSS_OVERS], "toss")
            put("toss", chose * nt + np.searchsorted(TOSS_OVERS, f["over"].to_numpy(), side="right") - 1, mask=(inn == 0) & (chose >= 0))
        p12 = f["pos12_b"].to_numpy().astype(np.int64)
        D.add("pos12", [f"pos{b}_wk{g}" for b in range(10) for g in range(3)], "sit")
        put("pos12", np.where(p12 >= 0, p12 * 3 + wkg, -1))
        n4 = f["need4_b"].to_numpy().astype(np.int64)
        D.add("need4", [f"need{b}_wk{g}" for b in range(nn) for g in range(3)], "sit")
        put("need4", np.where(n4 >= 0, n4 * 3 + wkg, -1))
        nrr = (len(RR4_EDGES) - 1) * (len(REM4_EDGES) - 1)
        D.add("rr4", [f"rr{b}" for b in range(nrr)], "sit")
        put("rr4", f["rr4_b"].to_numpy())
        ns = len(SPELL_EDGES)
        D.add("spell", [f"{g}_sp{k}" for g in ("pace", "spin") for k in range(ns)], "sit")
        put("spell", spin.astype(np.int64) * ns + f["spell_b"].to_numpy())
        if "stumps" in lam:   # the last fifteen overs of a day of ninety, and the first five of the next one
            gone = f["m_legal_before"].to_numpy().astype(np.int64)
            left = 540 - gone % 540
            D.add("stumps", ["last_over", "last_five", "last_fifteen", "first_five"], "stumps")
            put("stumps", np.select([left <= 6, left <= 30, left <= 90, (gone >= 540) & (left > 510)], [0, 1, 2, 3], -1))
        # a recognised batter left with the tail changes his game
        rb_row = f["role_bat_row"].to_numpy().astype(np.int64)
        D.add("tail", ["wk7", "wk8", "wk9"], "sit")
        put("tail", np.where((wk >= 7) & (rb_row <= 2), wk - 7, -1))
    # ---- bowling type
    sub = cat("bowl_subtype", SUBTYPES)
    D.add("sub", SUBTYPES, "l0")
    put("sub", sub)
    D.add("sub_lhb", [s + "_vsLHB" for s in SUBTYPES], "l0")
    put("sub_lhb", sub, mask=lhb)
    D.add("sub_ph", [f"{s}_p{p}" for s in SUBTYPES for p in range(3)], "cov")
    put("sub_ph", np.where(ph != 1, sub * 3 + ph, -1))
    # ---- environment: global year, host country, host country x season (random walks), venue
    yi = cat("year", idx["years"])
    D.add("gs", idx["years"], "gs")
    put("gs", yi)
    D.add("gs_ph", [f"{y}_p{p}" for y in idx["years"] for p in (0, 2)], "gs")
    put("gs_ph", np.where(ph != 1, yi * 2 + (ph == 2), -1))
    D.add("gs_spin", [f"{y}_spin" for y in idx["years"]], "gs")
    put("gs_spin", yi, mask=spin)
    if "gs_ov" in lam:   # ODIs: the shape of an innings has moved too, and not by whole phases
        D.add("gs_ov", [f"{y}_from_{o}" for y in idx["years"] for o in range(0, fmt.max_overs, 5)], "gs_ov")
        put("gs_ov", yi * RW_BLOCKS["gs_ov"] + f["over"].to_numpy().astype(np.int64) // 5)
    ci = cat("country", idx["comps"])
    D.add("comp", idx["comps"], "comp")
    put("comp", ci)
    D.add("comp_spin", [c + "_spin" for c in idx["comps"]], "comp")
    put("comp_spin", ci, mask=spin)
    D.add("comp_ph", [f"{c}_p{p}" for c in idx["comps"] for p in (0, 2)], "comp")
    put("comp_ph", np.where(ph != 1, ci * 2 + (ph == 2), -1))
    csi = cat("comp_season", idx["comp_seasons"])
    D.add("cs", idx["comp_seasons"], "cs")
    put("cs", csi)
    D.add("cs_spin", [c + "_spin" for c in idx["comp_seasons"]], "cs")
    put("cs_spin", csi, mask=spin)
    vi = cat("venue", idx["venues"])
    late = inn >= (1 if fmt.key == "odi" else 2)   # ODI: the chase; Test: third and fourth innings
    D.add("venue", idx["venues"], "venue")
    put("venue", vi)
    D.add("venue_late", idx["venues"], "venue2")
    put("venue_late", vi, mask=late)
    D.add("venue_spin", idx["venues"], "venue2")
    put("venue_spin", vi, mask=spin)
    if "dn" in lam:   # day-night Tests: the pink ball, on every delivery and on spin
        night = f["night"].to_numpy().astype(bool)
        D.add("dn", ["night", "night_spin"], "dn")
        put("dn", np.zeros(n, np.int64), mask=night)
        put("dn", np.ones(n, np.int64), mask=night & spin)
    # ---- home advantage
    bh, wh = f["bat_home"].to_numpy(), f["bowl_home"].to_numpy()
    if "own" in lam:   # a side in its own kind of conditions (Asia, or elsewhere) against one that is not
        own = own_edge(f)
        D.add("own", ["own_edge", "own_edge_spin"], "own")
        put("own", np.zeros(n, np.int64), mask=own != 0, v=own)
        put("own", np.ones(n, np.int64), mask=(own != 0) & spin, v=own)
    if fmt.key == "test":
        # Tests are almost never played on neutral ground, so a batting-home and a bowling-home term cannot be told
        # apart from the intercept (their sum is 1 on nearly every ball). One signed home edge instead: +1 when
        # the batting side is at home, -1 when the bowling side is, and a neutral ground sits half-way.
        edge = bh.astype(np.float32) - wh.astype(np.float32)
        if "rw_ha" in lam:   # the edge by calendar year, tied by a random walk (first year on the l0 ridge)
            D.add("ha_y", [x for y in idx["years"] for x in (y, y + "_spin")], "l0")
            put("ha_y", yi * 2, mask=edge != 0, v=edge)
            put("ha_y", yi * 2 + 1, mask=(edge != 0) & spin, v=edge)
        else:
            D.add("ha", ["home_edge", "home_edge_spin"], "l0")
            put("ha", np.zeros(n, np.int64), mask=edge != 0, v=edge)
            put("ha", np.ones(n, np.int64), mask=(edge != 0) & spin, v=edge)
    else:
        D.add("ha", ["bat_home", "bowl_home", "bat_home_spin", "bowl_home_spin"], "l0")
        put("ha", np.zeros(n, np.int64), mask=bh)
        put("ha", np.ones(n, np.int64), mask=wh)
        put("ha", np.full(n, 2), mask=bh & spin)
        put("ha", np.full(n, 3), mask=wh & spin)
    # ---- priors: role, experience by role, age, team, the other format's record
    rb = f["role_bat_row"].to_numpy().astype(np.int64)
    rw = f["role_bowl_row"].to_numpy().astype(np.int64)
    ne = len(fmt.exp_edges)
    D.add("bat_role", ROLES_BAT, "cov")
    put("bat_role", rb)
    D.add("bowl_role", ROLES_BOWL, "cov")
    put("bowl_role", rw)
    shared = "exp_x" in lam   # experience shared by a side's batters, its lower order, its seamers and its spinners, and each
    if shared:                # role's own departure from that on a heavier ridge: some role-by-experience cells hold one man
        D.add("bat_exp_all", [f"{g}_e{e}" for g in ("bat", "low") for e in range(ne)], "cov")
        put("bat_exp_all", (rb >= LOW_ORDER) * ne + f["exp_bat_row"].to_numpy())
        D.add("bowl_exp_all", [f"{g}_e{e}" for g in ("pace", "spin") for e in range(ne)], "cov")
        put("bowl_exp_all", (rw >= 3) * ne + f["exp_bowl_row"].to_numpy())
    D.add("bat_exp", [f"{r}_e{e}" for r in ROLES_BAT for e in range(ne)], "exp_x" if shared else "cov")
    put("bat_exp", rb * ne + f["exp_bat_row"].to_numpy())
    D.add("bowl_exp", [f"{r}_e{e}" for r in ROLES_BOWL for e in range(ne)], "exp_x" if shared else "cov")
    put("bowl_exp", rw * ne + f["exp_bowl_row"].to_numpy())
    na = len(AGE_LABELS)
    D.add("bat_age", AGE_LABELS, "cov")
    put("bat_age", f["age_bat_b"].to_numpy())
    D.add("bowl_age", [f"{g}_{a}" for g in ("pace", "spin") for a in AGE_LABELS], "cov")
    put("bowl_age", spin.astype(np.int64) * na + f["age_bowl_b"].to_numpy())
    D.add("bat_team", idx["teams"], "team")
    put("bat_team", cat("bat_team", idx["teams"]))
    D.add("bowl_team", idx["teams"], "team")
    put("bowl_team", cat("bowl_team", idx["teams"]))
    if "tier" in lam:   # sides outside the ten that have always played Tests: without it their men are pulled toward the ten's average
        for side in ("bat", "bowl"):
            D.add(side + "_tier", ["other"], "tier")
            put(side + "_tier", np.zeros(n, np.int64), mask=~f[side + "_team"].astype(str).isin(SENIOR).to_numpy())
    if "new" in lam:   # bowlers in their first two spans of experience. The rows of bowl_exp have one size between them, so near nothing that
        D.add("bowl_new", ["first", "second"], "new")      # what new men share was left to each one's own rating, which a man without one goes without
        e = f["exp_bowl_row"].to_numpy().astype(np.int64)
        put("bowl_new", np.where(e < 2, e, -1))
    if "xf" in lam:
        for pre, name in (("xb", "bat_xf"), ("xw", "bowl_xf")):
            D.add(name, [f"x{k}" for k in range(1, XF_LEVELS)] + ["rate_a", "rate_o"], "xf")
            xb = f[pre + "_b"].to_numpy().astype(np.int64)
            put(name, xb - 1)
            put(name, np.full(n, XF_LEVELS - 1), v=f[pre + "_a"].to_numpy())
            put(name, np.full(n, XF_LEVELS), v=f[pre + "_o"].to_numpy())
    if "dom" in lam:   # records outside the format (models/intl/records.py): two rates each, 0 without one
        for side, pre in PREFIX.items():
            src = SOURCES[fmt.key]
            D.add(side + "_dom", [f"{g}_{c}" for g in src for c in ("runs", "outs")], "dom")
            for j, g in enumerate(src):
                put(side + "_dom", np.full(n, 2 * j), v=f[f"{pre}_{g}_a"].to_numpy())
                put(side + "_dom", np.full(n, 2 * j + 1), v=f[f"{pre}_{g}_o"].to_numpy())
    # ---- players
    bi = pd.Series(np.arange(len(idx["bat"])), index=idx["bat"]).reindex(f["batter"].to_numpy()).fillna(-1).to_numpy().astype(np.int64)
    wi = pd.Series(np.arange(len(idx["bowl"])), index=idx["bowl"]).reindex(f["bowler"].to_numpy()).fillna(-1).to_numpy().astype(np.int64)
    early = f["bf_before"].to_numpy() < fmt.early_bf
    D.add("bat", idx["bat"], "bat")
    put("bat", bi)
    for s, msk in (("bat_pp", ph == 0), ("bat_death", ph == 2), ("bat_spin", spin), ("bat_early", early), ("bat_away", ~bh)):
        D.add(s, idx["bat"], "bat_split")
        put(s, bi, mask=msk)
    D.add("bowl", idx["bowl"], "bowl")
    put("bowl", wi)
    for s, msk in (("bowl_pp", ph == 0), ("bowl_death", ph == 2), ("bowl_lhb", lhb), ("bowl_away", ~wh)):
        D.add(s, idx["bowl"], "bowl_split")
        put(s, wi, mask=msk)
    ti = cat("bowl_subtype", TYPES6)
    D.add("bat_type", [f"{p}_{t}" for p in idx["bat"] for t in TYPES6], "bat_type")
    put("bat_type", np.where((bi >= 0) & (ti >= 0), bi * 6 + ti, -1))
    # ---- optional memory and break blocks (Tests; each on only when its penalty key is given)
    if "bat_recent" in lam or "bowl_recent" in lam:   # a player's shift over the last few years: a second, shorter memory
        recent = (f["date"] >= pd.Timestamp(idx["recent_from"])).to_numpy()
        for name, ix in (("bat_recent", bi), ("bowl_recent", wi)):
            if name in lam:
                D.add(name, idx["bat" if name == "bat_recent" else "bowl"], name)
                put(name, ix, mask=recent)
    if "ts" in lam:   # team x year walk on batting and bowling
        tl = [f"{t}|{y}" for t in idx["teams"] for y in idx["years"]]
        for name, col in (("ts_bat", "bat_team"), ("ts_bowl", "bowl_team")):
            D.add(name, tl, "ts")
            put(name, team_year_index(f, idx, col))
    if steps_on(lam):   # named breaks: open-ended steps from a date
        defs, dt = step_defs(), f["date"].to_numpy()
        for sid in steps_on(lam):
            s_ = defs[sid]
            on = dt >= np.datetime64(s_["date"])
            if s_["kind"] == "host":
                D.add("step_" + sid, [s_["who"], s_["who"] + "_spin"], "step_" + sid)
                m = on & (f["country"].astype(str) == s_["who"]).to_numpy()
                put("step_" + sid, np.zeros(n, np.int64), mask=m)
                put("step_" + sid, np.ones(n, np.int64), mask=m & spin)
            else:
                D.add("step_" + sid, [f"{s_['who']}_{s_['kind']}"], "step_" + sid)
                put("step_" + sid, np.zeros(n, np.int64), mask=on & (f[s_["kind"] + "_team"].astype(str) == s_["who"]).to_numpy())
    if "fade" in lam:                  # from here on the rows that `forecast_part` cuts off
        put_years(D, put, f, idx, lam["fade"], {"bat": bi, "bowl": wi})
    for name, key in RANDOM.items():
        if key in lam:   # a match the fit has not seen has no term
            D.add(name, idx[name], key)
            put(name, random_labels(f, name, lam).map({x: i for i, x in enumerate(idx[name])}).fillna(-1).to_numpy())
    X = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(n, D.p), dtype=np.float32)
    return D, X


def forecast_part(m):
    """A saved fit as a forecast and a rating use it: without its swings and its men's years (the last rows of the design), of which what is
    left in the matches to come goes into the men's own rows; with the overall level inside the block of overs, where every delivery has one
    row, and with the wickets down inside the block of innings, phase and wickets (their own rows stay, at nothing). "given": the same of the
    rates given the swings, for a fit that has them (priors.PriorFitter); the simulator, which draws the swings, runs on those."""
    gone = [b for b in (*PAST, *RANDOM) if b in m["blocks"]]
    if not gone and "level" not in m["blocks"] and "wk" not in m["blocks"]:
        return m
    p, top = min([m["blocks"][b][0] for b in gone] + [len(m["W"])]), int("level" in m["blocks"])       # its one row is the first

    def cut(W):
        W = W.copy()
        if top:
            o, labels, _ = m["blocks"]["io"]
            W[o:o + len(labels)] += W[0]
        if "wk" in m["blocks"]:     # wickets down by themselves go into the rows of innings x phase x wickets down
            (o, labels, _), (o2, downs, _) = m["blocks"]["ipw"], m["blocks"]["wk"]
            W[o:o + len(labels)] += np.tile(W[o2:o2 + len(downs)], (len(labels) // len(downs), 1))
            W[o2:o2 + len(downs)] = 0.0
        for b in gone:
            if b in PAST:
                man, _, last, left = careers(m["blocks"], b, m["lam"]["fade"])
                W[m["blocks"][PAST[b]][0] + man[last]] += left[last, None] * W[m["blocks"][b][0] + np.flatnonzero(last)]
        return W[top:p]
    keys = [RANDOM[b] for b in gone if b in RANDOM] + ["lv", "fade"]
    return {**m, "W": cut(m["W"]), "p": p - top, "blocks": {b: (v[0] - top, *v[1:]) for b, v in m["blocks"].items() if b not in (*gone, "level")},
            "idx": {k: v for k, v in m["idx"].items() if k not in (*gone, "fit_end")}, "lam": {k: v for k, v in m["lam"].items() if k not in keys},
            "start": {"W": m["W"], "blocks": m["blocks"]},      # the whole fit, for the next one to start from
            "swings": [b for b in gone if b in RANDOM],
            **({"sd": m["sd"][top:p]} if "sd" in m else {}), **({"given": cut(m["given"])} if m.get("given") is not None else {})}


def drawn_in(m, f, fmt, sizes):
    """A saved fit (forecast_part) with its men drawn in to where the next deliveries have them (narrow.py); the average man is that of the full members'
    last two years. f: the deliveries it was fitted on; sizes: the design's "narrow", or nothing."""
    from models.intl.narrow import SINCE, narrow
    if not sizes:
        return m
    full = f["bat_team"].astype(str).isin(FULL_MEMBERS) & f["bowl_team"].astype(str).isin(FULL_MEMBERS)
    f = f.assign(counted=full & (f["date"] > f["date"].max() - pd.Timedelta(days=SINCE)))
    return narrow(m, f, lambda rows: build_design(rows, m["idx"], fmt, m["lam"]), sizes, f["counted"].to_numpy())


def men_change(m):
    """Whether the men of a saved fit have years of their own (config.PAST), also when it is read as a forecast. What a man has left of his last
    year is then in his own row, however long ago that was."""
    return any(b in (m.get("start") or m)["blocks"] for b in PAST)


# %% fitter with random-walk blocks


def rw_walk(blocks):
    """(previous, current, penalty key, block) per pair of consecutive labels in each random-walk block. cs /
    cs_spin: a host country's seasons (labels 'country|season' are sorted, so contiguous and in time order);
    ts_*: a team's years; gs* and ha_y: years."""
    prev, cur, key, blk = [], [], [], []
    for name, width in RW_BLOCKS.items():
        if name not in blocks:
            continue
        o, labels, pen = blocks[name]
        m = len(labels) // width
        if name.startswith(RW_GROUPED):
            grp = [l.split("|")[0] for l in labels[::width]]
            i = np.array([k for k in range(1, m) if grp[k] == grp[k - 1]], dtype=np.int64)
        else:
            i = np.arange(1, m, dtype=np.int64)
        for k in range(width):
            prev.append(o + width * (i - 1) + k)
            cur.append(o + width * i + k)
            key += [pen] * len(i)
            blk += [name] * len(i)
    return np.concatenate(prev), np.concatenate(cur), np.array(key), np.array(blk)


def rw_pairs(blocks):
    """(previous, current, penalty key) of the random-walk pairs (see rw_walk)."""
    return rw_walk(blocks)[:3]


class RWFitter(Fitter):
    """Fitter whose season blocks are penalised on differences between consecutive seasons (a random walk).
    The first season of each chain keeps its ridge penalty; later ones are tied to the season before."""

    def __init__(self, X, y, w, D, lam):
        super().__init__(X, y, w, D, lam)
        self._copies, self.swing = None, np.ones(self.p)
        for name, (o, labels, k) in D.blocks.items():   # a block's own ridge, "ridge_<block>", in place of the one its key gives
            if "ridge_" + name in lam:
                self.pen[o:o + len(labels)] *= lam["ridge_" + name] / lam[k]
            for pre, cl in OF.items():   # in place of bat_wkt_mult
                if pre + name in lam:
                    self.pen[o:o + len(labels), cl] = lam.get("ridge_" + name, lam[k]) * lam[pre + name]
            if name in RANDOM:   # an old match counts for less, and so does what holds its swing near zero
                c = X[:, o:o + len(labels)].T
                self.swing[o:o + len(labels)] = np.asarray(c @ w).ravel() / np.maximum(c.getnnz(1), 1)
        self.pen *= self.swing[:, None]
        prev, cur, key, blk = rw_walk(D.blocks)
        self.pen[cur] = 0.0
        self.rw_l = np.array([lam.get("walk_" + b, lam[RW_LAM[b]] if b in RW_LAM else lam.get("rw_gs", lam["rw"])) for b in blk], float)
        self.rw_l = np.repeat(self.rw_l[:, None], KM, 1)
        for pre, cl in OF.items():
            self.rw_l[:, cl] *= np.array([lam.get(pre + "walk_" + b, 1.0) for b in blk])[:, None]
        self.rw_idx = (prev, cur)
        # Huber walk: quadratic for steps up to the knee, linear beyond, so a few seasons can jump. None = all quadratic
        hub = np.array([float(lam[HUBER[b]]) if b in HUBER and HUBER[b] in lam else np.inf for b in blk])[:, None]
        self.hub = hub if np.isfinite(hub).any() else None

    def pull(self, G):
        """X' G. The answer is overwritten by the next call."""
        import numba
        from models.ipl.fit import _xtg_rows
        if self._copies is None or len(self._copies) != numba.get_num_threads():
            self._copies = np.empty((numba.get_num_threads(), self.p, KM))
        _xtg_rows(self.X.indptr, self.X.indices, self.X.data, G, self._copies)
        return self._copies[0]

    def fg(self, theta):
        from models.ipl.fit import _softmax_grad, _xw
        W = theta.reshape(self.p, KM)
        X = self.X
        _xw(X.indptr, X.indices, X.data, W, self.eta)
        loss = _softmax_grad(self.eta, self.y, self.w, REF, self.G, self.Hb, False)
        loss += 0.5 * np.sum(self.pen * W * W)
        g = self.pull(self.G) + self.pen * W
        prev, cur = self.rw_idx
        d = W[cur] - W[prev]
        if self.hub is None:
            loss += 0.5 * np.sum(self.rw_l * d * d)
            gd = self.rw_l * d
        else:
            a, hb = np.abs(d), np.minimum(self.hub, 1e6)
            loss += 0.5 * np.sum(self.rw_l * np.where(a <= hb, d * d, 2 * hb * a - hb * hb))
            gd = self.rw_l * np.clip(d, -hb, hb)
        np.add.at(g, cur, gd)
        np.add.at(g, prev, -gd)
        self.nit += 1
        return loss, g.ravel()

    def hessian_diag(self):
        hd = super().hessian_diag()
        prev, cur = self.rw_idx
        l = np.broadcast_to(self.rw_l, (len(cur), KM))
        if self.hub is not None:   # beyond the knee the Huber curvature is zero; use the secant slope as a floor
            a = np.abs(self.W[cur] - self.W[prev])
            l = np.where(a <= self.hub, l, l * self.hub / np.maximum(a, 1e-12))
        np.add.at(hd, cur, l)
        np.add.at(hd, prev, l)
        return hd


# %% fit helpers


def make_fitter(X, y, w, D, lam):
    """The fitter the settings call for: ridges, or with lam["priors"] (the name of a file in static/) the covariances that
    models/intl/priors.py sized, one for every part of the design."""
    if not lam.get("priors"):
        assert "fade" not in lam, "men's levels by the year need sized priors"
        return RWFitter(X, y, w, D, lam)
    from models.intl.priors import PriorFitter, load
    d = load(lam["priors"])
    sizes, fitr = d["cov"], PriorFitter(X, y, w, D, lam, d["cov"]).told(d)
    missing = [q.name for q in fitr.parts if q.name not in sizes]
    if missing:
        raise ValueError(f"static/priors_{lam['priors']}.json has no size for {missing}")
    return fitr


def full(f):
    """The deliveries of innings played on full terms (ingest.full_terms): an over means something else in a game cut short."""
    return f[f["whole"] if "whole" in f else ~f["reduced"]].reset_index(drop=True)


def load(key):
    return full(pd.read_parquet(FORMATS[key].proc / "frame.parquet"))


def known_at(f, fmt, lam, date=None):
    """The deliveries as a fit or a forecast on `date` (default: now) sees them: each man with the record he had outside the format
    by then, on every ball he played. The fit learns what such a record is worth, and his own deliveries move him from there."""
    return records.frozen(f, records.load(fmt.proc), fmt.key, date) if "dom" in lam else f


def saved(fitr, f):
    """What a saved model.pkl keeps of a fitter with sized priors beyond its coefficients, None for one without: the rates given the
    swings, the priors, and what the fit does not know (models/intl/priors.py). f: the deliveries of the fit."""
    return dict(given=getattr(fitr, "given", None), priors=getattr(fitr, "sizes", None), doubt=fitr.doubt(f) if hasattr(fitr, "doubt") else None)


def fit_model(f, fmt, lam, half_life, ref_date, idx=None, maxiter=500, tol=1e-7, W0=None, verbose=False):
    idx = fit_idx(f, lam, ref_date, idx)
    w = weights(f["date"], ref_date, half_life)
    keep = w > 0.01
    fk = f[keep].reset_index(drop=True)
    D, X = build_design(fk, idx, fmt, lam)
    fitr = make_fitter(X, fk["y"].to_numpy(), w[keep], D, lam)
    t = time.time()
    if W0 is not None and W0.shape != (D.p, KM):
        W0 = None
    fitr.fit(W0=W0, maxiter=maxiter, tol=tol)
    if verbose:
        print(f"fit n={len(fk):,} p={D.p:,} iters={fitr.res.nit} {time.time() - t:.0f}s loss={fitr.res.fun:.1f}", flush=True)
    fitr.frame = fk
    return fitr, D, idx


def map_env(train, test):
    """A host-country season the training data has not seen takes that country's latest training season, and an
    unseen year the latest training year: what a projection does."""
    last = train.sort_values("date").groupby("country", observed=True)["comp_season"].last().astype(str)
    seen = set(train["comp_season"].astype(str).unique())
    cs = test["comp_season"].astype(str)
    test = test.copy()
    test["comp_season"] = pd.Categorical([c if c in seen else last.get(c.split("|")[0], c) for c in cs])
    ymax = train["year"].astype(str).max()
    test["year"] = pd.Categorical(np.minimum(test["year"].astype(str).to_numpy(), ymax))
    return test


def logloss_rows(X, y, W):
    P = probs_from_eta(predict_eta(X, W))
    return -np.log(np.clip(P[np.arange(len(y)), y], 1e-12, 1)), P


if __name__ == "__main__":
    key = sys.argv[1] if len(sys.argv) > 1 else "odi"
    fmt = FORMATS[key]
    f = load(key)
    fit_model(f, fmt, fmt.default_lam, fmt.default_half_life, f["date"].max(), maxiter=40, verbose=True)
