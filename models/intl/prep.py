"""Model frame for one format: match-state buckets, player styles, and the prior covariates.

Every prior covariate is measured as of the delivery (role so far, experience so far, age, the other
format's record before that date), so a forward holdout never sees a player's future.
"""
# %% imports
import json
import sys

import numpy as np
import pandas as pd

from models.intl.config import (AGE_EDGES, BAT_ROLE_EDGES, CLASSES, FORMATS, IPL_STYLES, LEAD2_EDGES, LEAD3_EDGES, META_RDA, MO_EDGES,
                                NEED4_EDGES, REM4_EDGES, RR4_EDGES, RRR_EDGES, SCORE1_EDGES, SPELL_EDGES,
                                STARTS, TEST_OVERS_NOMINAL)

XF_K = 300.0   # prior balls for the shrunk other-format rates
ROLE_INNINGS = 10   # innings (batters) or matches (bowlers) that make a man's role, in the fit as in a projection
XF_EDGES = [0, 1, 300, 1500]   # other-format experience: none, <300, 300-1499, 1500+ balls


def bucket(x, edges):
    return np.searchsorted(np.asarray(edges, float), np.asarray(x, float), side="right") - 1


def age_bucket(age):
    a = np.asarray(age, float)
    b = np.searchsorted(AGE_EDGES, np.nan_to_num(a, nan=-1), side="right") - 1
    return np.where(np.isnan(a) | (b < 0), len(AGE_EDGES), b).astype(np.int8)


def subtype_of(bowl_type, group):
    bt = bowl_type if isinstance(bowl_type, str) else ""
    if bt in ("RF", "RFM", "RM", "RMF", "RS"):
        return "pace_R"
    if bt in ("LF", "LFM", "LM", "LMF", "LS"):
        return "pace_L"
    if bt in ("OB", "LB", "SLA", "SLW"):
        return bt
    return "spin_U" if group == "spin" else "pace_U"


def group_of(bowl_type):
    """Pace or spin of a bowling type, None when it has none."""
    if not isinstance(bowl_type, str) or bowl_type in ("", "none"):
        return None
    return "pace" if bowl_type[0] in "RL" and bowl_type != "LB" else "spin"


# %% player metadata (styles, dates of birth, country)


def load_meta():
    """cricketdata::player_meta keyed by cricsheet id: dob, batting hand, bowling type."""
    if not META_RDA.exists():
        return fill_gaps(pd.DataFrame(columns=["dob", "bat_hand", "bowl_type", "country"]), espn_facts())
    import pyreadr
    from models.ipl.static.build_player_styles import norm_bat, norm_bowl
    m = list(pyreadr.read_r(str(META_RDA)).values())[0]
    m = m.dropna(subset=["cricsheet_id"]).drop_duplicates("cricsheet_id").set_index("cricsheet_id")
    out = pd.DataFrame(index=m.index)
    out["dob"] = pd.to_datetime(m["dob"], errors="coerce")
    out["bat_hand"] = [norm_bat(x) for x in m["batting_style"]]
    out["bowl_type"] = [norm_bowl(x)[0] for x in m["bowling_style"]]
    out["country"] = m["country"]
    return fill_gaps(out, espn_facts())


def espn_facts():
    """Facts read from ESPN's player pages (models/intl/players_espn.py), coded as the table's."""
    from models.intl.players_espn import known
    return known()


def fill_gaps(table, extra):
    """The table with its empty facts taken from `extra`; nothing the table already says is changed."""
    out = table.reindex(table.index.union(extra.index))
    out["dob"] = out["dob"].fillna(extra["dob"].reindex(out.index)) if len(extra) else out["dob"]
    for c in ("bat_hand", "bowl_type"):
        have = out[c].where(out[c].notna() & (out[c] != ""))
        new = extra[c].reindex(out.index) if len(extra) else have
        out[c] = have.fillna(new.where(new.notna() & (new != ""))).fillna("")
    return out


def bowler_features(b):
    g = b.groupby("bowler")
    cls = b["cls"]
    f = pd.DataFrame({"balls": g.size()})
    for c, lab in (("wide", "wide"), ("noball", "nb"), ("byes", "byes"), ("r0", "dot"), ("r6", "six"), ("r4", "four"),
                   ("wicket", "wkt")):
        f[lab] = (cls == c).groupby(b["bowler"]).mean()
    for p, lab in ((0, "p0"), (2, "p2")):
        f[lab] = (b["phase"] == p).groupby(b["bowler"]).mean()
    wk = b[cls == "wicket"]
    for kind, lab in (("stumped", "st"), ("lbw", "lbw"), ("bowled", "bwd")):
        f[lab] = (wk["wicket_kind"].astype(str) == kind).groupby(wk["bowler"]).mean()
    return f.fillna(0.0)


def known_facts(ids):
    """Hand, bowling type and group, birth date and country of any men, whether or not they have played the format: ESPN's page for
    the men looked up there, then the curated T20 file, then cricketdata. None where nobody says."""
    meta, espn = load_meta(), espn_facts()
    ipl = pd.read_csv(IPL_STYLES, dtype=str).drop_duplicates("cricsheet_id").set_index("cricsheet_id")
    st = pd.DataFrame(index=pd.Index(ids))
    blank = lambda s: s.where(s.notna() & (s != ""))
    first = lambda c: blank(espn[c].reindex(st.index)).fillna(blank(ipl[c].reindex(st.index))).fillna(blank(meta[c].reindex(st.index)))
    st["bat_hand"], bt = first("bat_hand"), first("bowl_type")
    st["bowl_type"] = bt.where(bt != "none")
    st["bowl_group"] = st["bowl_type"].map(group_of)
    st["dob"], st["meta_country"] = meta["dob"].reindex(st.index), meta["country"].reindex(st.index)
    return st


def load_styles(b):
    """Facts of the format's players (known_facts); bowlers without a pace/spin label are classed by a classifier on how their
    deliveries behave (flagged style_inferred)."""
    from sklearn.ensemble import GradientBoostingClassifier
    from sklearn.model_selection import cross_val_score
    st = known_facts(pd.unique(np.concatenate([b["batter"].unique(), b["non_striker"].unique(), b["bowler"].unique()])))
    st["style_inferred"] = False
    bf = bowler_features(b)
    lab = st["bowl_group"].reindex(bf.index)
    train = bf[lab.isin(["pace", "spin"]) & (bf["balls"] >= 120)]
    feats = [c for c in bf.columns if c != "balls"]
    clf = GradientBoostingClassifier(n_estimators=200, max_depth=3, learning_rate=0.05, subsample=0.8, random_state=0)
    y = (lab[train.index] == "spin").astype(int)
    acc = float(cross_val_score(clf, train[feats], y, cv=4, scoring="accuracy").mean())
    clf.fit(train[feats], y)
    need = bf.index[~lab.isin(["pace", "spin"])]
    if len(need):
        p = clf.predict_proba(bf.loc[need, feats])[:, 1]
        st.loc[need, "bowl_group"] = np.where(p > 0.5, "spin", "pace")
        st.loc[need, "style_inferred"] = True
    st["bowl_subtype"] = [subtype_of(t, g) for t, g in zip(st["bowl_type"], st["bowl_group"])]
    return st[["bat_hand", "bowl_type", "bowl_group", "style_inferred", "bowl_subtype", "dob", "meta_country"]], acc


def night_matches(m, path=None):
    """Ids of the matches of m that ESPN marks as day-night (none before late 2015, when Tests under lights began)."""
    path = path or STARTS
    if not path.exists():
        return set()
    t = pd.read_csv(path, dtype={"match_id": str})
    return set(t.loc[t["night"] == 1, "match_id"]) & set(m["match_id"].astype(str))


def chose_to_bat(b, m):
    """1 for every delivery of a match whose toss was won by a captain who chose to bat, 0 where he put the others in, -1 where it is not known."""
    said = pd.Series(m["toss_decision"].astype(str).to_numpy(), m["match_id"].astype(str)).map({"bat": 1, "field": 0})
    return b["match_id"].astype(str).map(said).fillna(-1).to_numpy().astype(np.int8)


def free_hits(b):
    """Whether each delivery is a free hit: the last ball before it in the innings, wides apart, was a no-ball (ODIs, from the
    1 October 2007 rule)."""
    cls = b["cls"].astype(str)
    last = cls.where(cls != "wide").groupby([b["match_id"], b["inn"]], observed=True)
    prev = last.ffill().groupby([b["match_id"], b["inn"]], observed=True).shift()
    return (prev.eq("noball") & (b["date"] >= "2007-10-01")).to_numpy()


# %% other-format record before each delivery


def _xfmt_cum(other, who):
    """Cumulative other-format totals per player at the start of each of his match dates."""
    cls = other["cls"].astype(str)
    if who == "batter":
        d = pd.DataFrame({"p": other["batter"], "date": other["date"], "n": (cls != "wide").astype(float),
                          "a": np.where(cls.isin(["r1", "r2", "r3", "r4", "r6", "noball", "runout"]), other["runs_bat"], 0).astype(float),
                          "b": ((cls == "wicket") | ((cls == "runout") & (other["player_out"] == other["batter"]))).astype(float)})
    else:
        d = pd.DataFrame({"p": other["bowler"], "date": other["date"], "n": (~cls.isin(["wide", "noball"])).astype(float),
                          "a": (other["runs_total"] - other["byes"]).astype(float), "b": (cls == "wicket").astype(float)})
    g = d.groupby(["p", "date"], sort=True)[["n", "a", "b"]].sum().reset_index()
    g[["n", "a", "b"]] = g.groupby("p")[["n", "a", "b"]].cumsum() - g[["n", "a", "b"]]   # totals before that date
    mu_a, mu_b = d["a"].sum() / d["n"].sum(), d["b"].sum() / d["n"].sum()
    last = d.groupby("p")[["n", "a", "b"]].sum()
    last_date = d.groupby("p")["date"].max()
    return g, (mu_a, mu_b), last, last_date


def xfmt_join(b, other, who):
    """For each row: the player's other-format experience bucket and shrunk log-rate ratios before the date."""
    if other is None or not len(other):
        z = np.zeros(len(b))
        return z.astype(np.int8), z, z, None
    g, (mu_a, mu_b), _, _ = _xfmt_cum(other, who)
    key = pd.DataFrame({"p": b[who].to_numpy(), "date": b["date"].to_numpy(), "i": np.arange(len(b))}).sort_values("date", kind="stable")
    m = pd.merge_asof(key, g.sort_values("date", kind="stable"), on="date", by="p", direction="backward", allow_exact_matches=True)
    m = m.sort_values("i")
    n, a, bb = (m[c].fillna(0.0).to_numpy() for c in ("n", "a", "b"))
    # merge_asof took the last other-format date <= this date; its row holds totals *before* that date, so the
    # other-format match on that same day (never the same match) is excluded: conservative
    xa = np.log((a + XF_K * mu_a) / (n + XF_K)) - np.log(mu_a)
    xb = np.log((bb + XF_K * mu_b) / (n + XF_K)) - np.log(mu_b)
    return bucket(n, XF_EDGES).astype(np.int8), xa, xb, (mu_a, mu_b)


def xfmt_current(other, who):
    """Current other-format covariates per player (all of his other-format record)."""
    if other is None or not len(other):
        return pd.DataFrame(columns=["xb", "xa", "xo"])
    _, (mu_a, mu_b), tot, _ = _xfmt_cum(other, who)
    out = pd.DataFrame(index=tot.index)
    out["xb"] = bucket(tot["n"], XF_EDGES)
    out["xa"] = np.log((tot["a"] + XF_K * mu_a) / (tot["n"] + XF_K)) - np.log(mu_a)
    out["xo"] = np.log((tot["b"] + XF_K * mu_b) / (tot["n"] + XF_K)) - np.log(mu_b)
    return out


# %% roles as a forecast knows them


def bat_role(pos):
    """Index in ROLES_BAT of a mean batting position."""
    return np.searchsorted(BAT_ROLE_EDGES, np.asarray(pos, float), side="left").astype(np.int8)


def bat_roles(b):
    """Each delivery's batter's mean position over his last ROLE_INNINGS innings, this one included (known when he walks in),
    and the role it makes. ratings.current_covariates takes the same mean today."""
    first = b.drop_duplicates(["match_id", "inn", "batter"])[["match_id", "inn", "batter", "bat_pos"]].copy()
    first["bat_pos_mean"] = first.groupby("batter")["bat_pos"].transform(lambda s: s.rolling(ROLE_INNINGS, min_periods=1).mean())
    pos = b[["match_id", "inn", "batter"]].merge(first, on=["match_id", "inn", "batter"], how="left")["bat_pos_mean"].to_numpy()
    return {"bat_pos_mean": pos, "role_bat_row": bat_role(pos)}


def crease(b):
    """What a delivery needs to know of the two men in and of the last wicket (roles must be set): the partner's role, the deliveries
    since a wicket last fell in the innings (-1 up to the first), and the legal balls the over has had. A partner who never faced a
    ball in the innings is placed by where he came in: next in after the wickets down."""
    inn = b["match_id"].astype(str) + "|" + b["inn"].astype(str)
    i = pd.factorize(inn)[0]
    role = b.assign(i=i, who=b["batter"].astype(str)).drop_duplicates(["i", "who"]).set_index(["i", "who"])["role_bat_row"]
    ns = role.reindex(pd.MultiIndex.from_arrays([i, b["non_striker"].astype(str)])).to_numpy(float)
    ns = np.where(np.isnan(ns), bat_role(b["wkts_before"].to_numpy() + 2), ns).astype(np.int8)
    n = np.arange(len(b))
    down = b["wkts_before"].to_numpy()
    new = np.r_[False, (i[1:] == i[:-1]) & (down[1:] > down[:-1])]       # the first delivery after a wicket, off whatever ball it fell
    fell = pd.Series(np.where(new, n - 1, np.nan)).groupby(i).ffill().to_numpy()
    legal = b["legal"].to_numpy().astype(int)
    over = pd.factorize(pd.Series(i).astype(str) + "|" + pd.Series(b["over"].to_numpy()).astype(str))[0]
    had = pd.Series(legal).groupby(over).cumsum().to_numpy() - legal
    return {"role_ns_row": ns, "since_w": np.where(np.isnan(fell), -1, n - np.nan_to_num(fell) - 1).astype(np.int16),
            "over_had": np.minimum(had, 5).astype(np.int8)}


def bowl_roles(b, cuts):
    """Each delivery's bowler's overs a match over his last ROLE_INNINGS matches before this one, and the role they make: pace or
    spin x part-time, regular, front-line (cuts: overs a match). A man who has not bowled before is placed by where he bats in
    this match: front-line at eight or lower (or if he never batted), a regular at six or seven, a part-timer above. Until
    22 December 2026 the overs of the match itself counted, so a newcomer's role said how well he was bowling."""
    lg = b[b["legal"]]
    pm = lg.groupby(["bowler", "match_id"], sort=False).size().rename("n").reset_index()
    pm["bowl_opm"] = pm.groupby("bowler")["n"].transform(lambda s: s.shift(1).rolling(ROLE_INNINGS, min_periods=1).mean()) / 6.0
    slot = b.groupby(["match_id", "batter"], sort=False)["bat_pos"].min()
    at = slot.reindex(pd.MultiIndex.from_frame(pm[["match_id", "bowler"]])).fillna(11).to_numpy()
    lo, hi = cuts
    pm["lvl"] = np.where(pm["bowl_opm"].isna(), np.select([at <= 5, at <= 7], [0, 1], 2),
                         np.select([pm["bowl_opm"] < lo, pm["bowl_opm"] < hi], [0, 1], 2))
    j = b[["bowler", "match_id"]].merge(pm, on=["bowler", "match_id"], how="left")
    return {"bowl_opm": j["bowl_opm"].to_numpy(), "role_bowl_row": (b["bowl_spin"].to_numpy().astype(int) * 3 + j["lvl"].fillna(0).to_numpy().astype(int)).astype(np.int8)}


# %% Test time model: overs available in a match


def overs_available(matches):
    """Kaplan-Meier estimate of the overs a Test has room for, by host country. A draw shows the overs that
    were available (time ran out); a result only shows that at least that many were. Countries with few Tests
    are shrunk toward the pooled curve. Returns {country: quantile table} and the typical (median) overs."""
    m = matches[matches["date"] >= "2010-01-01"]
    grid = np.arange(0, TEST_OVERS_NOMINAL + 1)

    def km(d):
        t = np.clip(np.round(d["m_legal"].to_numpy() / 6).astype(int), 1, TEST_OVERS_NOMINAL)
        ev = (d["result"].astype(str) == "draw").to_numpy()
        S = np.ones(len(grid))
        s = 1.0
        for k in grid[1:]:
            at_risk = (t >= k).sum()
            if at_risk > 0:
                s *= 1 - (ev & (t == k)).sum() / at_risk
            S[k] = s
        return S

    pooled = km(m)
    out = {}
    for c, d in m.groupby("country"):
        w = len(d) / (len(d) + 40.0)
        out[c] = w * km(d) + (1 - w) * pooled
    out["_pooled"] = pooled
    qs = (np.arange(40) + 0.5) / 40   # 40 equally likely values; the simulator draws one per match

    def quantiles(S):
        # survivors past 450 overs get the full five days
        cdf = 1 - S
        return [int(grid[min(np.searchsorted(cdf, q, side="left"), len(grid) - 1)]) if q < cdf[-1] else TEST_OVERS_NOMINAL
                for q in qs]

    return {c: quantiles(S) for c, S in out.items()}


def room_after(q, gone):
    """The overs a Test usually has room for once it has lasted so many: the median of the capacities q above that, or the largest of q."""
    q = np.sort(np.asarray(q, float))
    still = np.array([np.median(q[k:]) for k in range(len(q))] + [q[-1]])
    return still[np.searchsorted(q, gone, side="right")]


def time_left(b, m, avail_q, ahead=None):
    """For each delivery: the overs its match had room for (avail), the overs left (rem_ov), and in a fourth innings the bucket of
    runs needed an over by overs left (rr4_b). A draw had room for what it used. A match that was won had room for
    what Tests there that last so long usually have room for, and at least for the days it left unplayed, at a fifth of the usual Test a
    day. (Until 28 December 2026 a win had room for ten overs more than it used, so that with less than ten left only draws were seen.)
    ahead (a mask): deliveries of matches a forecast has yet to see the end of, for which it is what Tests there that have lasted so long
    usually have room for."""
    used, where_m = (m["m_legal"] / 6.0).to_numpy(), m["country"].astype(str).to_numpy()
    unplayed = 5 - np.minimum(m["n_days"].to_numpy(), 5) if "n_days" in m else np.zeros(len(m))
    room = used.copy()
    for c in np.unique(where_m):
        q, k = avail_q.get(c, avail_q["_pooled"]), (where_m == c) & (m["result"].astype(str) != "draw").to_numpy()
        room[k] = np.maximum(room_after(q, used[k]), used[k] + unplayed[k] * np.median(q) / 5)
    avail = b["match_id"].map(pd.Series(np.minimum(room, TEST_OVERS_NOMINAL + 10), index=m["match_id"])).astype("float32")
    if ahead is not None:
        gone, where = b["m_legal_before"].to_numpy() / 6.0, b["country"].astype(str).to_numpy()
        for c in np.unique(where[ahead]):
            k = ahead & (where == c)
            avail[k] = room_after(avail_q.get(c, avail_q["_pooled"]), gone[k])
    rem = (avail - b["m_legal_before"] / 6.0).clip(lower=1.0)
    rr = ((b["target"] - b["score_before"]) / rem).fillna(0)
    return {"avail": avail, "rem_ov": rem.astype("float32"),
            "rr4_b": np.where(b["inn"] == 4, bucket(rr.to_numpy(), RR4_EDGES) * 4 + bucket(rem.to_numpy(), REM4_EDGES), -1).astype(np.int8)}


def match_state(b, key):
    """The buckets the model reads a delivery's match state in, from the counts before it (over, wickets, balls faced, score, target,
    lead). models/intl/parity.py runs the simulator's deliveries through the same lines."""
    fmt = FORMATS[key]
    down, inn = b["wkts_before"].to_numpy(), b["inn"].to_numpy()
    s = {"phase": fmt.phase_of_over(b["over"].to_numpy()), "ovb": fmt.over_bucket(np.minimum(b["over"].to_numpy(), 10**6)),
         "wk_b": np.minimum(down, 9).astype(np.int8), "bf_b": bucket(b["bf_before"].to_numpy(), fmt.bf_edges).astype(np.int8)}
    need = b["target"] - b["score_before"]
    if key == "odi":
        rrr = need * 6.0 / (fmt.max_overs * 6 - b["legal_before"]).clip(lower=1)
        return {**s, "rrr": rrr.astype("float32"),
                "rrr_b": np.where(inn == 2, bucket(rrr.fillna(5.0).to_numpy(), RRR_EDGES), -1).astype(np.int8),
                "wih_b": np.select([down >= 7, down >= 4], [0, 1], 2).astype(np.int8)}      # wickets in hand 1-3, 4-6, 7-10
    lead = b["lead_before"].to_numpy()
    return {**s, "mo_b": bucket((b["m_legal_before"] / 6.0).to_numpy(), MO_EDGES).astype(np.int8),
            "wkg": np.select([down <= 3, down <= 6], [0, 1], 2).astype(np.int8),
            # the batting side's position: runs on the board, then the lead, then the runs still needed
            "pos12_b": np.select([inn == 1, inn == 2], [bucket(lead, SCORE1_EDGES), 5 + bucket(lead, LEAD2_EDGES)], -1).astype(np.int8),
            "lead3_b": np.where(inn == 3, bucket(lead, LEAD3_EDGES), -1).astype(np.int8),
            "need4_b": np.where(inn == 4, bucket(need.fillna(0).to_numpy(), NEED4_EDGES), -1).astype(np.int8),
            "spell_b": bucket((b["bowl_legal_before"] // 6).to_numpy(), SPELL_EDGES).astype(np.int8)}


# %% build


def build(key):
    fmt = FORMATS[key]
    b = pd.read_parquet(fmt.proc / "balls.parquet")
    m = pd.read_parquet(fmt.proc / "matches.parquet")
    okey = "test" if key == "odi" else "odi"
    opath = FORMATS[okey].proc / "balls.parquet"
    other = pd.read_parquet(opath, columns=["batter", "bowler", "date", "cls", "runs_bat", "runs_total", "byes",
                                            "player_out"]) if opath.exists() else None
    b["cls"] = b["cls"].astype(str)
    b["y"] = b["cls"].map({c: i for i, c in enumerate(CLASSES)}).astype(np.int8)
    b["legal"] = ~b["cls"].isin(["wide", "noball"])
    b["country"] = b["country"].astype(str)
    b["bat_home"] = (b["bat_team"].astype(str) == b["country"]).to_numpy()
    b["bowl_home"] = (b["bowl_team"].astype(str) == b["country"]).to_numpy()
    b["season"] = b["season"].astype(str)
    b["comp_season"] = b["country"] + "|" + b["season"]
    b["year"] = b["date"].dt.year.astype(str)
    b["night"] = b["match_id"].astype(str).isin(night_matches(m)).to_numpy()
    b["chose"] = chose_to_bat(b, m)
    # ---- match state
    avail_q = overs_available(m) if key == "test" else None
    for c, v in {**match_state(b, key), **(time_left(b, m, avail_q) if key == "test" else {"free_hit": free_hits(b)})}.items():
        b[c] = v
    # ---- styles
    st, acc = load_styles(b)
    b["bat_hand"] = b["batter"].map(st["bat_hand"]).fillna("U")
    b["bowl_subtype"] = b["bowler"].map(st["bowl_subtype"]).fillna("pace_U")
    b["bowl_spin"] = b["bowler"].map(st["bowl_group"]).eq("spin").to_numpy()
    # ---- experience, role and age as of the delivery
    faced = (b["cls"] != "wide").astype(np.int32)
    cum_f = faced.groupby(b["batter"]).cumsum() - faced
    b["exp_bat_row"] = bucket(cum_f.to_numpy(), fmt.exp_edges).astype(np.int8)
    lg = b["legal"].astype(np.int32)
    cum_w = lg.groupby(b["bowler"]).cumsum() - lg
    b["exp_bowl_row"] = bucket(cum_w.to_numpy(), fmt.exp_edges).astype(np.int8)
    for c, v in {**bat_roles(b), **bowl_roles(b, fmt.role_overs)}.items():
        b[c] = v
    for c, v in crease(b).items():
        b[c] = v
    for who, col in (("batter", "age_bat_b"), ("bowler", "age_bowl_b")):
        age = (b["date"] - b[who].map(st["dob"])).dt.days / 365.25
        b[col] = age_bucket(age.to_numpy())
    # ---- other-format record before the date
    for who, pre in (("batter", "xb"), ("bowler", "xw")):
        xb, xa, xo, _ = xfmt_join(b, other, who)
        b[pre + "_b"], b[pre + "_a"], b[pre + "_o"] = xb, xa.astype("float32"), xo.astype("float32")
    keep = ["match_id", "date", "season", "year", "country", "comp_season", "venue", "inn", "over", "ovb", "phase",
            "legal_before", "m_legal_before", "wk_b", "wkts_before", "bf_b", "bf_before", "batter", "non_striker", "bowler",
            "bat_team", "bowl_team", "bat_home", "bowl_home", "night", "bat_hand", "bowl_subtype", "bowl_spin", "y", "cls", "legal",
            "runs_bat", "runs_extras", "runs_total", "wides", "noballs", "byes", "wicket_kind", "player_out",
            "score_before", "target", "lead_before", "since_w", "over_had", "bat_pos", "bat_pos_mean", "bowl_opm", "role_bat_row", "role_ns_row", "role_bowl_row",
            "exp_bat_row", "exp_bowl_row", "age_bat_b", "age_bowl_b", "xb_b", "xb_a", "xb_o", "xw_b", "xw_a", "xw_o",
            "bowl_legal_before", "pp_type", "reduced", "whole", "winner", "result", "brun_before"]
    keep += ["rrr", "rrr_b", "wih_b", "free_hit"] if key == "odi" else ["avail", "mo_b", "rem_ov", "wkg", "lead3_b", "pos12_b", "need4_b", "rr4_b", "spell_b", "chose"]
    f = b[keep].reset_index(drop=True)
    for c in ("season", "year", "country", "comp_season", "venue", "bat_hand", "bowl_subtype", "cls", "bat_team", "bowl_team"):
        f[c] = f[c].astype("category")
    f.to_parquet(fmt.proc / "frame.parquet", index=False)
    st.to_parquet(fmt.proc / "styles.parquet")
    side = {"clf_acc": acc, "avail_q": avail_q}
    (fmt.proc / "prep.json").write_text(json.dumps(side))
    print(f"{key}: frame {len(f):,} rows; pace/spin classifier CV accuracy {acc:.3f}; "
          f"hand known {100 * (f['bat_hand'].astype(str) != 'U').mean():.1f}% of balls; "
          f"bowling type known {100 * (~f['bowl_subtype'].astype(str).str.endswith('_U')).mean():.1f}% of balls")
    return acc


if __name__ == "__main__":
    for k in (sys.argv[1:] or ["odi", "test"]):
        build(k)
