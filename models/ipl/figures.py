"""Batting and bowling figures added up from deliveries as a scorecard adds them, for the player pages of all three formats.

    from models.ipl.figures import raw_counts
    bat, bowl = raw_counts(frame)
"""
# %% imports
import pandas as pd

BOWLERS = {"bowled", "caught", "lbw", "stumped", "caught and bowled", "hit wicket"}
OTHERS = {"run out", "obstructing the field", "handled the ball", "hit the ball twice", "timed out"}     # nobody's wicket


# %% figures
def raw_counts(d):
    """(batting, bowling) by man. A man bats when he comes in, whether or not he faces, and is out whichever end he was at and whatever the
    ball counted as (one stumped off a wide is the bowler's wicket). A no-ball is a ball faced, and byes are not the bowler's."""
    cls, kind, who = d["cls"].astype(str), d["wicket_kind"].astype(str), d["batter"].astype(str)
    key = d["match_id"].astype(str) + ("|" + d["inn"].astype(str) if "inn" in d else "")       # one innings a side in the IPL's frame
    came = pd.concat([pd.DataFrame({"id": d[c].astype(str), "k": key}) for c in ("batter", "non_striker")]).drop_duplicates()
    b = pd.DataFrame({"balls": (cls != "wide").groupby(who).sum(),
                      "runs": d["runs_bat"].where(cls.isin(["r1", "r2", "r3", "r4", "r6", "noball", "runout"]), 0).groupby(who).sum(),
                      "outs": d.loc[kind.isin(BOWLERS | OTHERS), "player_out"].astype(str).value_counts(),
                      "inns": came.groupby("id").size()}).fillna(0).astype(int)
    w = pd.DataFrame({"id": d["bowler"].astype(str), "legal": ~cls.isin(["wide", "noball"]), "conc": d["runs_total"] - d["byes"], "wkt": kind.isin(BOWLERS),
                      "m": d["match_id"]}).groupby("id").agg(balls=("legal", "sum"), conc=("conc", "sum"), wkts=("wkt", "sum"), matches=("m", "nunique"))
    return b, w
