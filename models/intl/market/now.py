"""What the exchanges ask now for the Tests and ODIs on the Schedule sheet.

    q = now.quotes("test")                # one row per exchange and match
    now.attach(rows, q, old, when)        # r["market"] on each of schedule.py's fixtures that has a price

One listing a format from Kalshi (its open events, with the best bid and offer of every contract) and one from Polymarket (its open
events under the cricket tag). Both are public and need no key. This runs inside the twice-daily schedule build, so numpy and pandas are
all it may import, it never raises, and it leaves an exchange out after a few tries: Kalshi answers 429 to a quick second request.

An exchange's price for a match is the middle of the best bid and offer of each contract, scaled so that the results add up to one. It
has none when a contract lacks a bid or an offer, or when they are more than MAX_SPREAD apart. r["market"] holds the mean over the
exchanges (p_A, p_draw, p_B; ODIs have no draw, and a tie or a no result pays both sides half), when it was read, and the bids and
offers themselves. The page shows it beside the model's price; nothing in the model uses it.

A match under way keeps the price of the last build before it began: a price in play answers another question than the model's.

    python -m models.intl.market.now [test] [odi]
"""
# %% imports
import json
import sys
from datetime import datetime, timedelta, timezone

from models.intl.market import collect as c

KALSHI = {"test": "KXTESTMATCH", "odi": "KXODIMATCH"}       # the series Kalshi has listed new matches under since May 2026
MAX_SPREAD = 0.10                  # wider is not a price (odi.py has the case that set it)
NEAR = timedelta(hours=12)         # the exchange's start and the fixture's agree to this, or it is another match of the series
KEEP = timedelta(hours=36)         # an upcoming match keeps an older price for this long when an exchange does not answer
TRIES = 5


# %% the exchanges


def _utc(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def middle(q):
    """The middle of a (bid, offer), or None where it is no price."""
    bid, ask = q
    return (bid + ask) / 2 if bid and ask and 0 < bid < ask < 1 and ask - bid <= MAX_SPREAD + 1e-9 else None


def side(text):
    """A side's name as the fixtures have it: associates play ODIs that the exchanges list too."""
    from models.intl.schedule import norm_team
    return c.nation(text) or norm_team(text)


def kalshi(fmt):
    """[{source, a, b, start, legs {a, b, d: (bid, offer)}, volume, unit}] of the open Kalshi matches."""
    out = []
    r = c.get(f"{c.KALSHI}/events", {"series_ticker": KALSHI[fmt], "status": "open", "with_nested_markets": "true", "limit": 200}, tries=TRIES)
    for ev in r.get("events", []):
        ms = ev.get("markets") or []
        start = c.kalshi_start(ev, ms[0]) if ms and not c.NOT_SENIOR.search(ev.get("title") or "") else None
        both = lambda m: tuple(float(m.get(k) or 0) for k in ("yes_bid_dollars", "yes_ask_dollars"))
        who = [(m.get("yes_sub_title") or "").strip() for m in ms]
        level = [w.lower().startswith(("draw", "tie")) for w in who]
        sides = [(side(w), m) for w, m, d in zip(who, ms, level) if not d]
        if start is None or len(sides) != 2:
            continue
        legs = {"a": both(sides[0][1]), "b": both(sides[1][1]), **{"d": both(m) for m, d in zip(ms, level) if d}}
        out.append(dict(source="Kalshi", a=sides[0][0], b=sides[1][0], start=start, legs=legs, unit="contracts",
                        volume=sum(float(m.get("volume_fp") or 0) for m in ms)))
    return out


def poly_listing():
    """The open events under Polymarket's cricket tag: both formats read the same listing."""
    events, cursor = {}, None
    while True:
        r = c.get(f"{c.GAMMA}/events/keyset", {"tag_slug": "cricket", "closed": "false", "limit": 50, "after_cursor": cursor}, tries=TRIES)
        new = [e for e in r.get("events", []) if e["id"] not in events]
        events.update((e["id"], e) for e in new)
        cursor = r.get("next_cursor")
        if not cursor or not new:
            return list(events.values())


def polymarket(fmt, events):
    """The same for Polymarket: a Yes/No market a result in a Test, one market with the two sides as outcomes in an ODI."""
    from models.intl.market import odi
    both = lambda m: tuple(float(m.get(k) or 0) for k in ("bestBid", "bestAsk"))
    out = []
    for ev in events:
        t = c.poly_test(ev) if fmt == "test" else odi.poly_odi(ev, side)
        if not t or fmt == "test" and t[2] != "three_binary":
            continue
        a, b = t[:2]
        ms = ev["markets"] if fmt == "test" else [t[2]]
        start = c.poly_start(ev, ms[0])
        if start is None:
            continue
        if fmt == "test":
            item = lambda m: (m.get("groupItemTitle") or "").strip()
            legs = {"d" if item(m).lower() == "draw" else {a: "a", b: "b"}.get(c.nation(item(m))): both(m) for m in ms}
        else:
            bid, ask = both(ms[0])
            legs = {"a": (bid, ask), "b": (1 - ask, 1 - bid)}
        out.append(dict(source="Polymarket", a=a, b=b, start=start, legs=legs, unit="dollars", volume=sum(float(m.get("volumeNum") or 0) for m in ms)))
    return out


def quotes(fmts=("test", "odi")):
    """{format: rows of kalshi() and polymarket()}. An exchange that fails is left out, with a line in the log."""
    out = {f: [] for f in fmts}
    try:
        events = poly_listing()
        for f in fmts:
            out[f] += polymarket(f, events)
    except Exception as e:  # noqa: BLE001 (the schedule build must not break on a price)
        print(f"polymarket: no prices this run ({e!r})"[:300])
    for f in fmts:
        try:
            out[f] += kalshi(f)
        except Exception as e:  # noqa: BLE001
            print(f"kalshi {f}: no prices this run ({e!r})"[:300])
    return out


# %% on the fixtures


def price(found, results):
    """One match's price from its exchanges, oriented to side A and side B of the fixture; None without one."""
    rows, ps = [], []
    for q, flip in found:
        legs = {r: q["legs"].get({"A": "b", "B": "a"}.get(k, "d") if flip else {"A": "a", "B": "b"}.get(k, "d")) for r, k in results}
        mid = {r: middle(v) if v else None for r, v in legs.items()}
        if any(v is None for v in mid.values()):
            continue
        total = sum(mid.values())
        ps.append({r: v / total for r, v in mid.items()})
        rows.append({"name": q["source"], **{r[2:]: [round(x, 4) for x in v] for r, v in legs.items()}, "volume": round(q["volume"]), "unit": q["unit"]})
    return {**{r: round(sum(p[r] for p in ps) / len(ps), 4) for r, _ in results}, "from": sorted(rows, key=lambda r: r["name"])} if ps else None


def attach(rows, found, old=(), when=None):
    """Put `market` on every fixture that has a price: today's, or the last one before a match began. `old`: the fixtures published before."""
    when = when or datetime.now(timezone.utc)
    before = {str(r["id"]): r["market"] for r in old or () if r.get("market")}
    n = 0
    for r in rows:
        if not r.get("start_utc"):
            continue
        start = _utc(r["start_utc"])
        mine = {}
        for q in found or ():
            if {q["a"], q["b"]} == {r["A"], r["B"]} and abs(q["start"] - start) <= NEAR and when < min(q["start"], start):
                if q["source"] not in mine or abs(q["start"] - start) < abs(mine[q["source"]]["start"] - start):
                    mine[q["source"]] = q
        results = [("p_A", "A"), ("p_draw", "draw"), ("p_B", "B")] if r["fmt"] == "test" else [("p_A", "A"), ("p_B", "B")]
        m = price([(q, q["a"] != r["A"]) for q in mine.values()], results)
        if m:
            r["market"] = {"at": when.strftime("%Y-%m-%dT%H:%M:%SZ"), **m}
        else:
            kept = before.get(str(r["id"]))
            if kept and _utc(kept["at"]) < start and (when >= start or when - _utc(kept["at"]) <= KEEP):
                r["market"] = kept
        n += "market" in r
    return n


if __name__ == "__main__":
    for f, qs in quotes([a for a in sys.argv[1:] if a in KALSHI] or list(KALSHI)).items():
        for q in qs:
            print(f, json.dumps({**q, "start": q["start"].strftime("%Y-%m-%d %H:%M")}))
