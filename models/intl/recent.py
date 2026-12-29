"""Matches that ended after the last one in the data: what the scoreboard already says of them.

The ball-by-ball files come days after a match and the published ratings stand until the next refit, so a side that lost last week would be
priced as if it had not played, and expected to field the eleven of the month before. The scheduled refresh (models/intl/schedule.py) therefore
takes every finished match the data lacks from the fixtures feed: its result goes into the Elo half of the price (models/intl/elo_blend.py), its
elevens into the line-ups that the sides are expected to pick (models/intl/team.py). The ball model's ratings wait for the deliveries.

teams.json and elo.json name the matches they count ("counted", the last COUNTED_DAYS days)."""
# %% imports
from datetime import date, timedelta

from models.intl.team import USUAL_HALF_LIFE

COUNTED_DAYS = 120    # the exports list the matches of this many days before the last one they hold
LAG_DAYS = 14         # a match this much older than the last one in the data may still be missing from it; one older than that never came


# %% results
def points(fx):
    """What the first side of a finished match took from it: 1, 0, or a half for a draw or a tie (with or without a super over, as in the
    data). None when there was no result."""
    text = (fx.get("status_text") or "").lower()
    if "drawn" in text or "tied" in text:
        return 0.5
    return float(fx["winner"] == fx["teams"][0]) if " won" in text and fx.get("winner") in fx["teams"] else None


def back_to(last):
    """The first day to read results from, for data that ends on `last` (YYYY-MM-DD)."""
    return (date.fromisoformat(last) - timedelta(days=LAG_DAYS)).isoformat()


def unseen(fixtures, key, counted, last):
    """The finished matches of a format that the data lacks, oldest first. counted: the matches it holds, None in an export that does not
    say: then those that began after its last."""
    out = [f for f in fixtures if f["fmt"] == key and f["status"] == "post" and str(f["id"]) not in (counted or ())
           and (f["date"] >= back_to(last) if counted is not None else f["date"] > last)]
    return sorted(out, key=lambda f: (f.get("end_utc") or f["date"], str(f["id"])))


def in_play(fixtures, key):
    """The matches of a format that are being played, oldest first. They have no result yet, but both elevens are known, and the sides'
    next matches start from them."""
    return sorted((f for f in fixtures if f["fmt"] == key and f["status"] == "in"), key=lambda f: (f["date"], str(f["id"])))


# %% the usual XI
def recount(picked, xi):
    """The weights behind a side's usual XI ({man: weight}, models/intl/team.py) after one more team sheet."""
    out = {p: w * 0.5 ** (1 / USUAL_HALF_LIFE) for p, w in picked.items()}
    for p in xi:
        out[p] = out.get(p, 0.0) + 1.0
    return out


# %% the exports
def counted(m):
    """The ids of the matches of the last COUNTED_DAYS days of m (match_id, date)."""
    return sorted(m.loc[m["date"] >= m["date"].max() - timedelta(days=COUNTED_DAYS), "match_id"].astype(str))
