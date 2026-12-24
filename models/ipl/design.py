"""The T20 ball model's design in the shape of the ODI one (models/intl/fit.py): ten wicket states, seven batting roles as of the delivery,
what follows a wicket, who is in with whom, free hits, a home side, and swings. fit.build_design hands over to it when the settings
(`opts`) hold the terms of such a fit; the block names the older design shares with it mean the same in both."""
# %% imports
import numpy as np
import pandas as pd
import scipy.sparse as sp

from models.intl.config import ROLES_BAT, ROLES_BOWL
from models.intl.fit import RANDOM, SINCE_EDGES, SINCE_END, past_idx, put_years, random_labels
from models.ipl.config import TIERS, twelve
from models.ipl.crease import FARM, PAIR, pair_group, pair_rows
from models.ipl.fit import TYPES6, Design
from models.ipl.prep import AGE_LABELS, EARLY_BF, EXP_LABELS, SUBTYPES

MARKS = [20, 30, 40, 45, 50, 60, 80, 90, 95, 100, 110]        # a batter's own score: the first of each row


# %% design


def build(f, cov, players_bat, players_bowl, venues, comps, comp_seasons, opts):
    """The registry of blocks and the sparse matrix of the deliveries f. opts: {"lam": the terms that are on, "years": labels of the
    calendar years}; everything else as fit.build_design has it. cov is read for the leagues a man has played in; his role, his experience
    and his age are those of the delivery."""
    lam, years = opts["lam"], opts["years"]
    D, n = Design(), len(f)
    ar, rows, cols, vals = np.arange(n, dtype=np.int64), [], [], []

    def put(name, ix, mask=None, v=None):
        ix = np.asarray(ix, dtype=np.int64)
        ok = ix >= 0 if mask is None else (mask & (ix >= 0))
        rows.append(ar[ok])
        cols.append(D.off(name) + ix[ok])
        vals.append(np.ones(int(ok.sum()), np.float32) if v is None else np.asarray(v, np.float32)[ok])

    def cat(col, labels):
        return f[col].astype(str).map({c: i for i, c in enumerate(labels)}).fillna(-1).to_numpy().astype(np.int64)

    col = lambda c: f[c].to_numpy().astype(np.int64)
    zero, one = np.zeros(n, np.int64), np.ones(n, np.int64)
    inn, ov, ph, wk, rrr = col("inn") - 1, col("over"), col("phase"), np.minimum(col("wkts_before"), 9), col("rrr_b")
    spin, lhb, faced = f["bowl_spin"].to_numpy().astype(bool), (f["bat_hand"].astype(str) == "L").to_numpy(), f["bf_before"].to_numpy()
    # ---- the state of the match
    if "lv" in lam:                  # a saved fit has it in the rows of overs (intl.fit.forecast_part)
        D.add("level", ["all"], "lv")
        put("level", zero)
    D.add("io", [f"i{i + 1}_o{o}" for i in range(2) for o in range(20)], "l0")
    put("io", inn * 20 + ov)
    D.add("ipw", [f"i{i + 1}_p{p}_w{w}" for i in range(2) for p in range(3) for w in range(10)], "l0")
    put("ipw", inn * 30 + ph * 10 + wk)
    D.add("cell", [f"i{i + 1}_o{o}_w{w}" for i in range(2) for o in range(20) for w in range(10)], "cell")
    put("cell", (inn * 20 + ov) * 10 + wk)
    D.add("bf", [f"p{p}_bf{b}" for p in range(3) for b in range(9)], "l0")
    put("bf", ph * 9 + col("bf_b"))
    D.add("chase", [f"p{p}_rrr{r}" for p in range(3) for r in range(8)], "l0")
    put("chase", np.where(rrr >= 0, ph * 8 + rrr, -1))
    if "chase_hi" in lam:
        rr = f["rrr"].to_numpy()
        hb = np.where(rr >= 24, 1, np.where(rr >= 20, 0, -1))
        D.add("chase_hi", [f"p{p}_{b}" for p in range(3) for b in ("rrr20-24", "rrr24+")], "chase_hi")
        put("chase_hi", np.where((rrr >= 0) & (hb >= 0), ph * 2 + hb, -1))
    if "ev" in lam:                  # a free hit, and the last ball of a full first innings
        D.add("ev", ["free_hit", "last_ball"], "ev")
        put("ev", zero, mask=f["free_hit"].to_numpy().astype(bool))
        put("ev", one, mask=(inn == 0) & (col("legal_before") == 119))
    if "since" in lam:               # deliveries after a wicket: the new man's rows, then those of the one who stayed
        since, ns = col("since_w"), len(SINCE_EDGES)
        D.add("since", [f"{w}_{b}" for w in ("new", "old") for b in SINCE_EDGES], "since")
        put("since", (faced > since) * ns + np.searchsorted(SINCE_EDGES, since, side="right") - 1, mask=(since >= 0) & (since < SINCE_END))
    if "pair" in lam:
        pair, farm = pair_rows(pair_group(f["role_bat_row"].to_numpy()), pair_group(f["role_ns_row"].to_numpy()), f["over_had"].to_numpy())
        D.add("pair", [f"{x}_with_{y}" for x in PAIR for y in PAIR], "pair")
        put("pair", pair)
        D.add("farm", [f"{x}_b{b}" for x in FARM for b in range(6)], "farm")
        put("farm", farm)
    if "had" in lam:
        D.add("had", [f"b{b}" for b in range(6)], "had")
        put("had", col("over_had"))
    if "mark" in lam:
        D.add("mark", [f"from_{s}" for s in MARKS], "mark")
        put("mark", np.searchsorted(MARKS, f["brun_before"].to_numpy(), side="right") - 1)
    if "fresh" in lam:
        done = f["bowl_legal_before"].to_numpy()
        D.add("fresh", ["first_ball", "first_over"], "fresh")
        put("fresh", np.select([done == 0, done < 6], [0, 1], -1))
    if "spin_ov" in lam:
        D.add("spin_ov", [f"o{o}" for o in range(0, 20, 2)], "spin_ov")
        put("spin_ov", ov // 2, mask=spin)
    # ---- bowling type
    sub = cat("bowl_subtype", SUBTYPES)
    D.add("sub", SUBTYPES, "l0")
    put("sub", sub)
    D.add("sub_lhb", [s + "_vsLHB" for s in SUBTYPES], "l0")
    put("sub_lhb", sub, mask=lhb)
    D.add("sub_ph", [f"{s}_p{p}" for s in SUBTYPES for p in range(3)], "cov")
    put("sub_ph", np.where(ph != 1, sub * 3 + ph, -1))
    # ---- calendar year, league, league season, ground, home side
    if "gs" in lam:
        year = np.minimum(f["date"].dt.year.to_numpy(), int(years[-1]))      # a year still to come is like the last
        yi = pd.Series(year).astype(str).map({y: i for i, y in enumerate(years)}).fillna(-1).to_numpy().astype(np.int64)
        D.add("gs", years, "gs")
        put("gs", yi)
        D.add("gs_ph", [f"{y}_p{p}" for y in years for p in (0, 2)], "gs")
        put("gs_ph", np.where((ph != 1) & (yi >= 0), yi * 2 + (ph == 2), -1))
    ci, si, vi = cat("comp", comps), cat("comp_season", comp_seasons), cat("venue", venues)
    D.add("comp", comps, "comp")
    put("comp", ci)
    D.add("comp_ph", [f"{c}_p{p}" for c in comps for p in (0, 2)], "comp")
    put("comp_ph", np.where((ph != 1) & (ci >= 0), ci * 2 + (ph == 2), -1))
    D.add("cs", comp_seasons, "cs")
    put("cs", si)
    D.add("cs_ph", [f"{c}_p{p}" for c in comp_seasons for p in (0, 2)], "cs")
    put("cs_ph", np.where((ph != 1) & (si >= 0), si * 2 + (ph == 2), -1))
    if "cs_spin" in lam:
        D.add("cs_spin", [c + "_spin" for c in comp_seasons], "cs_spin")
        put("cs_spin", si, mask=spin)
    if "twelve" in lam:              # twelve men a side
        more = twelve(f["comp"], f["date"])
        D.add("twelve", ["all", "p0", "p2"], "twelve")
        put("twelve", zero, mask=more)
        put("twelve", np.where(ph != 1, 1 + (ph == 2), -1), mask=more)
    D.add("venue", venues, "venue")
    put("venue", vi)
    D.add("venue_i2", venues, "venue2")
    put("venue_i2", vi, mask=inn == 1)
    D.add("venue_spin", venues, "venue2")
    put("venue_spin", vi, mask=spin)
    if "ha" in lam:
        D.add("ha", ["bat_home", "bowl_home"], "ha")
        put("ha", zero, mask=f["bat_home"].to_numpy())
        put("ha", one, mask=f["bowl_home"].to_numpy())
    # ---- what men of a kind share
    rb, rw, ne = col("role_bat_row"), col("role_bowl_row"), len(EXP_LABELS)
    D.add("bat_role", ROLES_BAT, "cov")
    put("bat_role", rb)
    D.add("bowl_role", ROLES_BOWL, "cov")
    put("bowl_role", rw)
    D.add("bat_exp", [f"{r}_{e}" for r in ROLES_BAT for e in EXP_LABELS], "cov")
    put("bat_exp", rb * ne + col("exp_bat_row"))
    D.add("bowl_exp", [f"{r}_{e}" for r in ROLES_BOWL for e in EXP_LABELS], "cov")
    put("bowl_exp", rw * ne + col("exp_bowl_row"))
    D.add("bat_age", AGE_LABELS, "cov")
    put("bat_age", col("age_bat_b"))
    D.add("bowl_age", [f"{g}_{a}" for g in ("pace", "spin") for a in AGE_LABELS], "cov")
    put("bowl_age", spin.astype(np.int64) * len(AGE_LABELS) + col("age_bowl_b"))
    for side, who in (("bat", "batter"), ("bowl", "bowler")):
        t = cov[[f"{side}_tier_{t}" for t in TIERS]].reindex(f[who].to_numpy()).fillna(0).to_numpy()
        D.add(side + "_tier", TIERS, "cov")
        for k in range(1, len(TIERS)):
            put(side + "_tier", np.full(n, k), mask=t[:, k] > 0, v=t[:, k])
    # ---- men
    place = lambda ids, who: pd.Series(np.arange(len(ids)), index=ids).reindex(f[who].to_numpy()).fillna(-1).to_numpy().astype(np.int64)
    bi, wi, ti = place(players_bat, "batter"), place(players_bowl, "bowler"), cat("bowl_subtype", TYPES6)
    D.add("bat", players_bat, "bat")
    put("bat", bi)
    for name, m in (("bat_pp", ph == 0), ("bat_death", ph == 2), ("bat_spin", spin), ("bat_early", faced < EARLY_BF)):
        D.add(name, players_bat, "bat_split")
        put(name, bi, mask=m)
    D.add("bowl", players_bowl, "bowl")
    put("bowl", wi)
    for name, m in (("bowl_pp", ph == 0), ("bowl_death", ph == 2), ("bowl_lhb", lhb)):
        D.add(name, players_bowl, "bowl_split")
        put(name, wi, mask=m)
    if "bat_type" in lam:
        D.add("bat_type", [f"{p}_{t}" for p in players_bat for t in TYPES6], "bat_type")
        put("bat_type", np.where((bi >= 0) & (ti >= 0), bi * 6 + ti, -1))
    if "fade" in lam:                # men who change: a fit's deliveries only, like the swings (a saved fit has what is left of them in "bat" and "bowl")
        put_years(D, put, f, past_idx(f, f["date"].max()), lam["fade"], {"bat": bi, "bowl": wi})
    # ---- swings: how far a match, an innings, a man's day lie from all this
    for name, key in RANDOM.items():
        if key in lam:
            code, labels = pd.factorize(random_labels(f, name, lam), sort=True)
            labels = np.asarray(labels, object)
            if len(labels) and labels[0] == "":
                code, labels = code - 1, labels[1:]
            if len(labels):
                D.add(name, labels, key)
                put(name, code)
    X = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(n, D.p), dtype=np.float32)
    return D, X
