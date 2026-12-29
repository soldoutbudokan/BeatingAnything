"""Model frame: context features, player styles (with pace/spin inference), player covariates."""
# %% imports
import numpy as np
import pandas as pd

from models.intl.prep import ROLE_INNINGS, bat_role, bat_roles, bowl_roles, crease, free_hits
from models.ipl import players
from models.ipl.config import CLASSES, FRAME, FRANCHISE, PEOPLE, PROC, STYLES, TIER_OF, TIERS

BF_EDGES = [0, 1, 3, 6, 10, 15, 20, 30, 45, 10**6]   # balls-faced buckets: 0,1-2,3-5,6-9,10-14,15-19,20-29,30-44,45+
BF_LABELS = ["0", "1-2", "3-5", "6-9", "10-14", "15-19", "20-29", "30-44", "45+"]
RRR_EDGES = [-1e9, 6, 7.5, 9, 10.5, 12, 14, 17, 1e9]
RRR_LABELS = ["<6", "6-7.5", "7.5-9", "9-10.5", "10.5-12", "12-14", "14-17", "17+"]
SUBTYPES = ["pace_R", "pace_L", "OB", "LB", "SLA", "SLW", "pace_U", "spin_U"]
EARLY_BF = 10  # settling split: first 10 balls of an innings
EXP_EDGES = [0, 60, 200, 600, 1500, 4000]  # career deliveries buckets for the experience prior
EXP_LABELS = ["<60", "60-199", "200-599", "600-1499", "1500-3999", "4000+"]
AGE_EDGES = [0, 20, 22, 24, 26, 28, 30, 32, 34, 36, 38]   # age buckets; index len(AGE_EDGES) = unknown DOB
AGE_LABELS = ["<20", "20-21", "22-23", "24-25", "26-27", "28-29", "30-31", "32-33", "34-35", "36-37", "38+", "unknown"]
BOWL_CUTS = (1.5, 2.75)        # overs a match that part a part-timer from a regular bowler, and a regular from a front-line one
HOME_MATCHES, HOME_SHARE = 3, 0.8      # a ground's side in a league season: at least three matches there, the same side in 80% of them
STAYS = 0.5                  # and of a ground that was its own the season before, half of them: relocated matches of others are played there too
KNOCK_OUT = "final|qualifier|eliminat|knockout|challenger|play-?off"       # the stages of a season after its league matches


def load_dob():
    """Birth dates by cricsheet id; ESPN's where the table has none (models/intl/players_espn.py)."""
    from models.intl.players_espn import known
    return players.table().set_index("cricsheet_id")["dob"].dropna().combine_first(known()["dob"].dropna())


def age_bucket(age):
    a = np.asarray(age, float)
    b = np.searchsorted(AGE_EDGES, np.nan_to_num(a, nan=-1), side="right") - 1
    return np.where(np.isnan(a) | (b < 0), len(AGE_EDGES), b).astype(np.int8)


def subtype_of(bowl_type, group):
    bt = (bowl_type or "")
    if bt in ("RF", "RFM", "RM", "RMF", "RS"):
        return "pace_R"
    if bt in ("LF", "LFM", "LM", "LMF", "LS"):
        return "pace_L"
    if bt in ("OB", "LB", "SLA", "SLW"):
        return bt
    if group == "pace":
        return "pace_U"
    if group == "spin":
        return "spin_U"
    return "pace_U"


def bucket(x, edges):
    return np.searchsorted(np.asarray(edges), x, side="right") - 1


# %% load styles and infer missing pace/spin


def bowler_features(b):
    g = b.groupby("bowler")
    legal = b["legal"].astype(float)
    f = pd.DataFrame({
        "balls": g.size(),
        "pp": g["phase"].apply(lambda s: (s == 0).mean()),
        "death": g["phase"].apply(lambda s: (s == 2).mean()),
        "wide": g["cls"].apply(lambda s: (s == "wide").mean()),
        "nb": g["cls"].apply(lambda s: (s == "noball").mean()),
        "byes": g["cls"].apply(lambda s: (s == "byes").mean()),
        "dot": g["cls"].apply(lambda s: (s == "r0").mean()),
        "six": g["cls"].apply(lambda s: (s == "r6").mean()),
        "four": g["cls"].apply(lambda s: (s == "r4").mean()),
        "wkt": g["cls"].apply(lambda s: (s == "wicket").mean()),
    })
    wk = b[b["cls"] == "wicket"].groupby("bowler")["wicket_kind"].agg(
        st=lambda s: (s == "stumped").mean(), lbw=lambda s: (s == "lbw").mean(),
        bwd=lambda s: (s == "bowled").mean(), n="size")
    f = f.join(wk).fillna({"st": 0, "lbw": 0, "bwd": 0, "n": 0})
    return f


def load_styles(b):
    s = pd.read_csv(STYLES, dtype=str).drop_duplicates("cricsheet_id").set_index("cricsheet_id")
    bowlers = pd.Index(b["bowler"].unique())
    batters = pd.Index(pd.unique(np.concatenate([b["batter"].unique(), b["non_striker"].unique()])))
    allp = bowlers.union(batters)
    st = pd.DataFrame(index=allp)
    st["bat_hand"] = s["bat_hand"].reindex(allp)
    st["bowl_type"] = s["bowl_type"].reindex(allp)
    st["bowl_group"] = s["bowl_group"].reindex(allp)
    st["style_source"] = s["source"].reindex(allp)
    # ESPN's word where the table has none
    from models.intl.players_espn import known
    from models.intl.prep import group_of
    k = known().reindex(allp)
    st["bat_hand"] = st["bat_hand"].fillna(k["bat_hand"].where(k["bat_hand"].isin(["L", "R"])))
    new = st["bowl_type"].isna() & k["bowl_type"].map(group_of).isin(["pace", "spin"])
    st.loc[new, "bowl_type"], st.loc[new, "bowl_group"], st.loc[new, "style_source"] = k["bowl_type"], k["bowl_type"].map(group_of), "espn"
    st["style_inferred"] = False
    # classifier for bowlers lacking a pace/spin label
    from sklearn.ensemble import GradientBoostingClassifier
    bf = bowler_features(b)
    lab = st["bowl_group"].reindex(bf.index)
    train = bf[lab.isin(["pace", "spin"]) & (bf["balls"] >= 60)]
    y = (lab[train.index] == "spin").astype(int)
    feats = ["pp", "death", "wide", "nb", "byes", "dot", "six", "four", "wkt", "st", "lbw", "bwd"]
    clf = GradientBoostingClassifier(n_estimators=200, max_depth=3, learning_rate=0.05, subsample=0.8, random_state=0)
    from sklearn.model_selection import cross_val_score
    acc = cross_val_score(clf, train[feats], y, cv=4, scoring="accuracy").mean()
    clf.fit(train[feats], y)
    need = bf.index[~lab.isin(["pace", "spin"])]
    if len(need):
        p = clf.predict_proba(bf.loc[need, feats])[:, 1]
        st.loc[need, "bowl_group"] = np.where(p > 0.5, "spin", "pace")
        st.loc[need, "style_inferred"] = True
        st.loc[need, "p_spin"] = p
    st["bowl_subtype"] = [subtype_of(t if isinstance(t, str) else "", g) for t, g in zip(st["bowl_type"], st["bowl_group"])]
    st.attrs["clf_acc"] = float(acc)
    return st, float(acc)


# %% build model frame


def home_sides(m):
    """The side at home in each match, by match_id: of a league, the one side that plays in at least 80% of the season's league-stage matches at
    the ground (three or more), or in half of them if the ground was its own by that count the season before; None in internationals and at shared or neutral grounds. The fixture list says it before a ball is bowled. The
    knock-outs do not count towards it, since others play them at the same ground, but a side that reaches one there is at home."""
    m = m[m["comp"].astype(str) != "T20I"]
    m = pd.DataFrame({"id": m["match_id"].to_numpy(), "season": m["comp_season"].astype(str).to_numpy(), "venue": m["venue"].astype(str).to_numpy(),
                      "a": m["team1"].astype(str).to_numpy(), "b": m["team2"].astype(str).to_numpy(),
                      "league": ~m["stage"].astype(str).str.contains(KNOCK_OUT, case=False).to_numpy()})
    m["at"] = m["season"] + "|" + m["venue"]
    n = m[m["league"]].groupby("at").size()
    t = m[m["league"]].melt(id_vars=["id", "at"], value_vars=["a", "b"], value_name="side").groupby(["at", "side"]).size().rename("k").reset_index()
    t = t[t["at"].map(n) >= HOME_MATCHES]
    own = t[t["k"] >= HOME_SHARE * t["at"].map(n)].drop_duplicates("at", keep=False)
    # the season before, of the same league: names sort by year within one
    names, one = sorted(m["season"].unique()), own.set_index("at")["side"].to_dict()
    before = {b: a for a, b in zip(names, names[1:]) if a.split("|")[0] == b.split("|")[0]}
    was = [one.get(f"{before.get(at.split('|')[0] + '|' + at.split('|')[1])}|{at.split('|')[2]}") for at in t["at"]]
    stays = t[(was == t["side"]) & (t["k"] >= STAYS * t["at"].map(n)) & ~t["at"].isin(own["at"])]
    side = m["at"].map(pd.concat([own, stays]).set_index("at")["side"])
    return pd.Series(side.where((side == m["a"]) | (side == m["b"]), None).to_numpy(), index=m["id"].to_numpy())


def of_delivery(b):
    """What the design takes from the state of play and from each man's past, as of the delivery (columns of the frame): his role and his
    partner's, the deliveries since a wicket, the balls of the over so far, the bowler's role and his balls in the innings, free hits."""
    out = bat_roles(b)
    b = b.assign(**out)
    legal = b["legal"].astype(int)
    out |= {**crease(b), **bowl_roles(b, BOWL_CUTS), "free_hit": free_hits(b),
            "bowl_legal_before": (legal.groupby([b["match_id"], b["inn"], b["bowler"]], observed=True).cumsum() - legal).to_numpy()}
    return out


def build():
    b = pd.read_parquet(PROC / "balls.parquet")
    b = b[(b["innings"].isin([1, 2])) & (~b["super_over"])].copy()
    b["cls"] = b["cls"].astype(str)
    b["y"] = b["cls"].map({c: i for i, c in enumerate(CLASSES)}).astype(np.int8)
    b["legal"] = ~b["cls"].isin(["wide", "noball"])
    b["phase"] = np.select([b["over"] < 6, b["over"] < 15], [0, 1], 2).astype(np.int8)
    b["wk_b"] = np.minimum(b["wkts_before"], 7).astype(np.int8)
    b["bf_b"] = bucket(b["bf_before"].to_numpy(), BF_EDGES).astype(np.int8)
    balls_left = (120 - b["legal_before"]).clip(lower=1)
    need = b["target"] - b["score_before"]
    rrr = need * 6 / balls_left
    b["rrr"] = rrr.astype("float32")
    b["rrr_b"] = np.where(b["innings"] == 2, bucket(rrr.fillna(8).to_numpy(), RRR_EDGES), -1).astype(np.int8)
    # season labels: IPL "2007/08" etc -> calendar year of the matches
    b["season"] = b["season"].astype(str)
    ipl = b["comp"] == "IPL"
    b.loc[ipl, "season"] = b.loc[ipl, "date"].dt.year.astype(str)
    b["comp_season"] = b["comp"].astype(str) + "|" + b["season"]
    st, acc = load_styles(b)
    b["bat_hand"] = b["batter"].map(st["bat_hand"]).fillna("U")
    b["bowl_subtype"] = b["bowler"].map(st["bowl_subtype"]).fillna("pace_U")
    b["bowl_spin"] = b["bowler"].map(st["bowl_group"]).eq("spin")
    b["tier"] = b["comp"].astype(str).map(TIER_OF).fillna("assoc")
    b["inn"] = b["innings"].astype(np.int8)
    for c, v in of_delivery(b).items():
        b[c] = v
    m = pd.read_parquet(PROC / "matches.parquet", columns=["match_id", "comp", "venue", "team1", "team2", "stage"])
    home = b["match_id"].map(home_sides(m.merge(b.drop_duplicates("match_id")[["match_id", "comp_season"]], on="match_id"))).astype(object)
    b["bat_home"], b["bowl_home"] = ((b[c].astype(str) == home).to_numpy() for c in ("bat_team", "bowl_team"))
    b["franchise"] = b["comp"].astype(str).isin(FRANCHISE)
    # experience at the time of each delivery (balls faced / bowled before it, all T20s): avoids the
    # survivorship bias of using career totals (players who failed early stay "inexperienced" forever)
    faced = (b["cls"] != "wide").astype(np.int32)
    cum_f = faced.groupby(b["batter"]).cumsum() - faced
    b["exp_bat_row"] = (np.searchsorted(EXP_EDGES, cum_f.to_numpy(), side="right") - 1).astype(np.int8)
    lg = b["legal"].astype(np.int32)
    cum_w = lg.groupby(b["bowler"]).cumsum() - lg
    b["exp_bowl_row"] = (np.searchsorted(EXP_EDGES, cum_w.to_numpy(), side="right") - 1).astype(np.int8)
    # match conditions recoverable from cricsheet (each kept in the model only if it helps the holdout):
    #  day game = the earlier match of a double-header (two matches in one competition on one date);
    #  wear = matches already played at the venue in this league-season (pitches wear);
    #  toss_bat = the toss winner chose to bat (a signal of the expected pitch)
    mm = b.drop_duplicates("match_id")[["match_id", "comp", "date", "venue", "toss_decision", "comp_season"]].copy()
    mm["mid_num"] = pd.to_numeric(mm["match_id"], errors="coerce")
    grp = mm.groupby(["comp", "date"], observed=True)["mid_num"]
    mm["day"] = ((grp.transform("size") >= 2) & (mm["mid_num"] == grp.transform("min"))).astype(np.int8)
    mm = mm.sort_values(["date", "mid_num"])
    mm["wear_n"] = mm.groupby(["comp_season", "venue"], observed=True).cumcount()
    mm["wear_b"] = np.select([mm["wear_n"] < 2, mm["wear_n"] < 5], [0, 1], 2).astype(np.int8)
    mm["toss_bat"] = (mm["toss_decision"].astype(str) == "bat").astype(np.int8)
    for c in ("day", "wear_b", "toss_bat"):
        b[c] = b["match_id"].map(mm.set_index("match_id")[c]).fillna(0).astype(np.int8)
    # age at the time of each delivery (years); unknown DOB -> own bucket
    dob = load_dob()
    for who, col in (("batter", "age_bat_b"), ("bowler", "age_bowl_b")):
        d = b[who].map(dob)
        age = (b["date"] - d).dt.days / 365.25
        b[col] = age_bucket(age.to_numpy())
    # player covariates (career, unweighted)
    cov = player_covariates(b, st)
    cov["dob"] = cov.index.map(dob)
    cols = ["match_id", "comp", "comp_season", "season", "date", "venue", "innings", "over", "phase",
            "legal_before", "wk_b", "bf_b", "bf_before", "rrr_b", "rrr", "batter", "non_striker", "bowler",
            "bat_hand", "bowl_subtype", "bowl_spin", "y", "cls", "legal", "runs_bat", "runs_extras",
            "runs_total", "wides", "noballs", "byes", "wicket_kind", "player_out", "wkts_before",
            "score_before", "target", "bat_pos", "bat_team", "bowl_team", "reduced", "tier",
            "brun_before", "winner", "toss_winner", "toss_decision", "non_boundary", "ns_bf_before",
            "exp_bat_row", "exp_bowl_row", "age_bat_b", "age_bowl_b", "day", "wear_b", "toss_bat", "inn", "bat_pos_mean", "role_bat_row",
            "role_ns_row", "since_w", "over_had", "bowl_opm", "role_bowl_row", "free_hit", "bowl_legal_before", "bat_home", "bowl_home", "franchise"]
    b = b[cols].reset_index(drop=True)
    for c in ["comp", "comp_season", "season", "venue", "bat_hand", "bowl_subtype", "cls", "tier"]:
        b[c] = b[c].astype("category")
    b.to_parquet(FRAME, index=False)
    st.to_parquet(PROC / "styles.parquet")
    cov.to_parquet(PROC / "covariates.parquet")
    return acc


def player_covariates(b, st):
    # batter role from median batting position (first ball of each innings)
    first = b.drop_duplicates(["match_id", "innings", "batter"])
    pos = first.groupby("batter")["bat_pos"].median()
    role_bat = pd.cut(pos, [0, 2.5, 4.5, 7.5, 20], labels=["open", "top", "middle", "lower"]).astype(str)
    # bowler role: overs per match bowled
    ov = b[b["legal"]].groupby(["bowler", "match_id"]).size().groupby("bowler").mean() / 6
    grp = st["bowl_group"].reindex(ov.index).fillna("pace").replace("none", "pace")
    lvl = pd.cut(ov, [-1, 1.5, 2.75, 10], labels=["part", "reg", "front"]).astype(str)
    role_bowl = grp + "_" + lvl
    # tier shares
    tb = b.groupby(["batter", "tier"], observed=True).size().unstack(fill_value=0).reindex(columns=TIERS, fill_value=0)
    tw = b.groupby(["bowler", "tier"], observed=True).size().unstack(fill_value=0).reindex(columns=TIERS, fill_value=0)
    tb = tb.div(tb.sum(axis=1), axis=0)
    tw = tw.div(tw.sum(axis=1), axis=0)
    allp = st.index
    cov = pd.DataFrame(index=allp)
    cov["role_bat"] = role_bat.reindex(allp).fillna("lower")
    cov["bat_pos_med"] = pos.reindex(allp)
    cov["role_bowl"] = role_bowl.reindex(allp).fillna("pace_part")
    cov["overs_per_match"] = ov.reindex(allp)
    # his roles today as the newer design counts them (models/ipl/design.py), from his last ten innings and ten matches with the ball; a man who
    # has not batted goes in at ten
    lately = lambda s, who: s.groupby(who).apply(lambda x: x.tail(ROLE_INNINGS).mean())
    cov["now_bat"] = bat_role(lately(first["bat_pos"], first["batter"]).reindex(allp).fillna(10.0).to_numpy())
    pm = b[b["legal"]].groupby(["bowler", "match_id"], sort=False).size() / 6.0
    opm = lately(pm, pm.index.get_level_values(0)).reindex(allp).fillna(0.0).to_numpy()
    cov["now_bowl"] = st["bowl_group"].eq("spin").to_numpy().astype(int) * 3 + np.select([opm < BOWL_CUTS[0], opm < BOWL_CUTS[1]], [0, 1], 2)
    # experience (career deliveries) -> low-sample players regress toward the weaker mean of low-sample players
    nb = b[b["cls"] != "wide"].groupby("batter").size().reindex(allp).fillna(0)
    nw = b[b["legal"]].groupby("bowler").size().reindex(allp).fillna(0)
    cov["exp_bat"] = np.searchsorted(EXP_EDGES, nb.to_numpy(), side="right") - 1
    cov["exp_bowl"] = np.searchsorted(EXP_EDGES, nw.to_numpy(), side="right") - 1
    cov["career_balls_faced"] = nb.astype(int)
    cov["career_balls_bowled"] = nw.astype(int)
    for t in TIERS:
        cov["bat_tier_" + t] = tb[t].reindex(allp).fillna(0)
        cov["bowl_tier_" + t] = tw[t].reindex(allp).fillna(0)
    return cov


if __name__ == "__main__":
    acc = build()
    print(f"frame built; pace/spin classifier CV accuracy={acc:.3f}")
