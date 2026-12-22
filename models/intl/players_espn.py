"""Birth dates, batting hands and bowling styles from ESPN's public player pages, for men our player table lacks.

The table (cricketdata, read by models/intl/prep.py) stops in early 2025, so a man who has come in since had no age, and a
classifier guessed how he bowls. This asks the feed the schedule already uses for each of them, once, and keeps the answers
in models/intl/static/players_espn.csv. prep.load_meta fills the table's gaps from that file and never overrides it.

    python -m models.intl.players_espn          (men of the Test, ODI and recent IPL frames who still lack a fact)
"""
# %% imports
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import date

import pandas as pd

from models.intl.config import FORMATS, PEOPLE, STATIC
from models.ipl.static.build_player_styles import norm_bat, norm_bowl

API = "https://site.api.espn.com/apis/common/v3/sports/cricket/athletes/"
OUT = STATIC / "players_espn.csv"
COLS = ["cricsheet_id", "cricinfo", "name", "dob", "bat_style", "bowl_style", "fetched"]
WAIT = 1.0            # seconds between requests
IPL_SINCE = "2023-01-01"


# %% reading an answer
def parse(answer):
    """name, dob (YYYY-MM-DD), bat_style and bowl_style of one player's page; None where the page has nothing."""
    a = answer.get("athlete") or {}
    style = lambda k: next((s.get("description") for s in a.get(k) or [] if s.get("description")), None)
    dob = pd.to_datetime(a.get("displayDOB"), format="%d/%m/%Y", errors="coerce")
    return dict(name=a.get("displayName"), dob=None if pd.isna(dob) else str(dob.date()), bat_style=style("batStyle"),
                bowl_style=style("bowlStyle"))


def coded(facts):
    """parse()'s answer as the simulator's roles want it: hand (L or R), group (pace or spin) and sub (the bowling subtype); None
    where the page has nothing."""
    from models.intl.prep import group_of, subtype_of
    t = norm_bowl(facts.get("bowl_style"))[0]
    g = group_of(t)
    return dict(hand=norm_bat(facts.get("bat_style")) or None, group=g, sub=subtype_of(t, g) if g else None)


def known():
    """The answers so far, keyed by cricsheet id, coded as the player table is: dob, bat_hand, bowl_type."""
    if not OUT.exists():
        return pd.DataFrame(columns=["dob", "bat_hand", "bowl_type"])
    d = pd.read_csv(OUT, dtype=str).drop_duplicates("cricsheet_id").set_index("cricsheet_id")
    return pd.DataFrame({"dob": pd.to_datetime(d["dob"], errors="coerce"), "bat_hand": [norm_bat(x) for x in d["bat_style"]],
                         "bowl_type": [norm_bowl(x)[0] for x in d["bowl_style"]]}, index=d.index)


# %% who lacks a fact
def missing():
    """{cricsheet id: cricinfo id} of the men without a birth date or a batting hand, or who have bowled with a guessed type."""
    ids = pd.read_csv(PEOPLE, usecols=["identifier", "key_cricinfo"], dtype=str).dropna().drop_duplicates("identifier")
    ids = ids.set_index("identifier")["key_cricinfo"]
    need = set()
    for fmt in FORMATS.values():
        st = pd.read_parquet(fmt.proc / "styles.parquet")
        bowled = set(pd.read_parquet(fmt.proc / "frame.parquet", columns=["bowler"])["bowler"])
        need |= set(st.index[st["dob"].isna() | st["bat_hand"].isna() | (st["bowl_type"].isna() & st.index.isin(bowled))])
    from models.ipl.config import PROC
    if (PROC / "covariates.parquet").exists():
        f = pd.read_parquet(PROC / "frame.parquet", columns=["comp", "date", "batter", "bowler"])
        f = f[(f["comp"].astype(str) == "IPL") & (f["date"] >= IPL_SINCE)]
        st, cov = pd.read_parquet(PROC / "styles.parquet"), pd.read_parquet(PROC / "covariates.parquet")
        men = pd.Index(sorted(set(f["batter"]) | set(f["bowler"])))
        gap = st["bat_hand"].reindex(men).isna() | (st["bowl_type"].reindex(men).isna() & men.isin(set(f["bowler"])))
        if "dob" in cov:
            gap |= cov["dob"].reindex(men).isna()
        need |= set(men[gap])
    return {p: ids[p] for p in sorted(need) if p in ids.index}


# %% ask
def fetch(cricinfo, tries=3):
    req = urllib.request.Request(API + str(int(float(cricinfo))), headers={"User-Agent": "research-client"})
    for k in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return {}
            if k == tries - 1:
                raise
        except (urllib.error.URLError, TimeoutError):
            if k == tries - 1:
                raise
        time.sleep(5 * (k + 1))


def main():
    old = pd.read_csv(OUT, dtype=str) if OUT.exists() else pd.DataFrame(columns=COLS)
    todo = {p: c for p, c in missing().items() if p not in set(old["cricsheet_id"])}
    print(len(todo), "players to ask for", flush=True)
    rows = []
    for p, c in todo.items():
        rows.append(dict(cricsheet_id=p, cricinfo=str(int(float(c))), **parse(fetch(c)), fetched=str(date.today())))
        time.sleep(WAIT)
    d = pd.concat([old, pd.DataFrame(rows, columns=COLS)], ignore_index=True).sort_values("cricsheet_id")
    d.to_csv(OUT, index=False)
    print(len(d), "players on file;", int(d["dob"].notna().sum()), "with a birth date,", int(d["bowl_style"].notna().sum()), "with a bowling style")


if __name__ == "__main__":
    sys.exit(main())
