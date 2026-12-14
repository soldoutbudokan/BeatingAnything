#!/usr/bin/env python3
"""Always-on edge watcher for Ontario books: straight prices and boosts against a worst-case fair price.

Each cycle pulls the reference boards (FanDuel and Pinnacle, through the PointsBet gap monitor's tested parsers), the
target book boards (PROLINE+ via Kambi's public offering API; BetMGM Ontario once its endpoint is confirmed), and any
boosts listed in config/edge-watch-boosts.json or tagged as boosts by Kambi. For every target price it computes

  fair  = the most conservative no-vig probability for that selection: the minimum over the multiplicative, additive,
          power and Shin methods, per reference book, then (by default) the minimum across FanDuel and Pinnacle
  EV    = target decimal price x fair - 1

and pushes a phone alert (ntfy) for anything at or above --min-ev (default 5%) that it has not reported in the last
24 hours. Each alert names the book, selection, game and start time (Toronto), offered and fair odds, edge and the
devig method and reference book that set the fair price.

A boost whose legs sit in one game is never priced as independent legs. It goes to the agent queue
(data/live/edge-watch/needs_agent.jsonl) for a correlated price; that is the only part left for an agent.

Read-only: never logs in, opts in, places a bet, or touches a betslip.

Run from the repo root:
  python -m tools.edge_watch --once                        # one cycle, print what it finds
  python -m tools.edge_watch --loop 5                      # every 5 minutes
  NTFY_TOPIC=<private topic> python -m tools.edge_watch --loop 5            # pings at 5% and up
  python -m tools.edge_watch --once --min-ev 0.02                              # lower the bar for one run
  FD_REGION=nj python -m tools.edge_watch --once           # cloud-reachable FanDuel twin (US prices, ~99% identical)

Ontario hosts (FanDuel ON, PROLINE+, BetMGM ON) answer only from a Canadian residential connection, with curl_cffi
installed for a browser TLS profile (see the PointsBet monitor's notes). Pinnacle and FanDuel NJ answer plain clients.

Status of each source (December 14, 2026):
  pinnacle     working: the hourly power-rankings job reads it from GitHub's runners
  fanduel      working: the PointsBet monitor read FanDuel NJ from the cloud and FanDuel ON from Tirth's Mac
  proline      NOT VERIFIED: standard Kambi offering API shape; OLG's operator code is unknown.
               Run tools/probe_edge_sources.py at home and set KAMBI_HOST / KAMBI_OPERATOR.
  betmgm_on    NOT BUILT: needs the Ontario site's public access id and the CDS fixture call confirmed by the probe
"""
# %% imports and settings
import argparse
import json
import math
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from tools import collect_pointsbet_live_alternates as C

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/live/edge-watch"
BOOSTS_FILE = ROOT / "config/edge-watch-boosts.json"
KAMBI_HOST = os.environ.get("KAMBI_HOST", "eu-offering-api.kambicdn.com")
KAMBI_OPERATOR = os.environ.get("KAMBI_OPERATOR", "")  # PROLINE+'s operator code; unknown until the probe runs at home
KAMBI_QS = "lang=en_CA&market=CA&client_id=2&channel_id=1&includeParticipants=true"
KAMBI_LEAGUES = {"nhl": "ice_hockey/nhl", "nba": "basketball/nba", "nfl": "american_football/nfl", "mlb": "baseball/mlb"}
NTFY = os.environ.get("NTFY_SERVER", "https://ntfy.sh")
TORONTO = ZoneInfo("America/Toronto")
BOOK_NAMES = {"proline": "PROLINE+", "betmgm": "BetMGM", "betmgm_on": "BetMGM"}
MIN_EV = float(os.environ.get("EDGE_MIN_EV", "0.05"))  # alert at or above this edge; Tirth asked for 5%
METHODS = ("multiplicative", "additive", "power", "shin")


# %% devig
def implied(prices):
    return [1 / p for p in prices]


def devig(prices, method):
    """No-vig probabilities for one complete market (decimal prices of every outcome)."""
    q = implied(prices)
    s = sum(q)
    n = len(q)
    if method == "multiplicative":
        return [x / s for x in q]
    if method == "additive":
        return [x - (s - 1) / n for x in q]
    if method == "power":  # p_i = q_i ** k with k chosen so the p_i sum to one
        lo, hi = 1.0, 10.0
        for _ in range(100):
            k = (lo + hi) / 2
            lo, hi = (k, hi) if sum(x ** k for x in q) > 1 else (lo, k)
        return [x ** ((lo + hi) / 2) for x in q]
    if method == "shin":  # Shin (1993): z is the share of insider money implied by the overround
        def probs(z):
            return [(math.sqrt(z * z + 4 * (1 - z) * x * x / s) - z) / (2 * (1 - z)) for x in q]
        lo, hi = 0.0, 0.5
        for _ in range(100):
            z = (lo + hi) / 2
            lo, hi = (z, hi) if sum(probs(z)) > 1 else (lo, z)
        return probs((lo + hi) / 2)
    raise ValueError(method)


def worst_case_fair(prices, i):
    """Smallest no-vig probability for outcome i across the four methods, with each method's value."""
    by = {m: devig(prices, m)[i] for m in METHODS}
    return min(by.values()), by


def one_sided_fair(price, margin):
    """Fair probability for a price quoted without its other side, given an assumed margin on that market."""
    return 1 / (price * (1 + margin))


def ev(price, fair):
    return price * fair - 1


# %% reference fair price for a target row
def reference_prices(idx, players, r):
    """Decimal prices of the full market at the reference book, with the target selection first; None if incomplete."""
    if r["kind"] == "moneyline3":
        sides = [r["sel"]] + [s for s in ("home", "away", "draw") if s != r["sel"]]
        rows = [idx.get(C.row_key(r, s)) for s in sides]
    else:
        opp = C.opposite(r)
        if opp is None:
            return None
        rows = [C.lookup(idx, players, r, r["sel"]), C.lookup(idx, players, r, opp[0], opp[1])]
    if any(x is None for x in rows):
        return None
    return [x["price"] for x in rows]


def fair_for(r, refs, rule="min"):
    """{fair, by_book}; refs maps book -> (idx, players). rule: min across books, or one book's name."""
    by_book = {}
    for book, (idx, players) in refs.items():
        prices = reference_prices(idx, players, r)
        if prices:
            f, by = worst_case_fair(prices, 0)
            by_book[book] = dict(fair=round(f, 4), prices=prices, methods={k: round(v, 4) for k, v in by.items()})
    if not by_book:
        return None
    pool = by_book if rule == "min" else {b: v for b, v in by_book.items() if b.startswith(rule)}
    if not pool:
        return None
    book = min(pool, key=lambda b: pool[b]["fair"])
    methods = pool[book]["methods"]
    method = min(methods, key=methods.get)
    return dict(fair=pool[book]["fair"], ref_book=book, method=method, ref_prices=pool[book]["prices"], by_book=by_book)


# %% PROLINE+ via Kambi's public offering API (shape verified on other Kambi books, not yet on OLG)
def kambi_get(path):
    return C.get(f"https://{KAMBI_HOST}/offering/v2018/{KAMBI_OPERATOR}/{path}{'&' if '?' in path else '?'}{KAMBI_QS}",
                 {"Accept": "application/json", "Origin": "https://www.proline.ca", "Referer": "https://www.proline.ca/"})


def kambi_events(league, t0, horizon):
    d = kambi_get(f"listView/{KAMBI_LEAGUES[league]}/all/all/matches.json?useCombined=true")
    out = {}
    for item in d.get("events", []):
        e = item.get("event", {})
        st = C.ts(e.get("start"))
        if e.get("state") != "NOT_STARTED" or not st or not (t0 - timedelta(minutes=5) <= st <= horizon):
            continue
        out[str(e["id"])] = dict(id=str(e["id"]), league=league, home=e.get("homeName", ""), away=e.get("awayName", ""), start=st)
    return out


def kambi_kind(label):
    s = label.lower()
    if "period" in s or "half" in s or "quarter" in s or "inning" in s:
        return None  # full-game markets only in the starter
    if s.startswith(("moneyline", "match odds")) or s in ("full time", "match"):
        return "moneyline"
    if "handicap" in s or "puck line" in s or "point spread" in s or "run line" in s:
        return "spread"
    if s.startswith("total") and "by" not in s:
        return "total"
    return "prop"


def kambi_stat(label):
    """'Goals scored by the player - Including Overtime' -> 'goals' (Kambi wording, mapped through the monitor's stat names)."""
    s = re.sub(r"\s*-\s*including overtime.*$", "", label, flags=re.I)
    s = re.sub(r"\b(scored|made|recorded)?\s*by the player\b|\bplayer'?s?\b|\bplayer to (score|record)\b", " ", s, flags=re.I)
    return C.canon_stat(s.strip())


def kambi_rows(ev, offers):
    """Kambi bet offers for one event -> rows in the gap monitor's schema, plus offers tagged as boosts."""
    rows, boosts = [], []
    base = dict(book="proline", league=ev["league"], game=ev["id"], home=ev["home"], away=ev["away"], start=ev["start"].isoformat(), event=ev["id"],
                period=0, side=None, updated=None, age_min=None, limit=None, main=True, player=None, player_key=None, stat=None)
    for o in offers:
        if o.get("suspended"):
            continue
        label = (o.get("criterion") or {}).get("label", "")
        tags = [t.upper() for t in o.get("tags", [])]
        if any("BOOST" in t for t in tags) or "boost" in label.lower():
            boosts.append(dict(label=label, tags=tags, outcomes=[dict(label=x.get("label"), odds=(x.get("odds") or 0) / 1000) for x in o.get("outcomes", [])]))
            continue
        kind = kambi_kind(label)
        if not kind:
            continue
        for x in o.get("outcomes", []):
            if x.get("status", "OPEN") != "OPEN" or not x.get("odds"):
                continue
            price = round(x["odds"] / 1000, 4)
            line = (x.get("line") or 0) / 1000
            typ = x.get("type", "")
            if kind == "prop":
                stat = kambi_stat(label)
                player = x.get("participant")
                if not stat or not player or typ not in ("OT_OVER", "OT_UNDER"):
                    continue
                rows.append(dict(base, kind="prop", sel="over" if typ == "OT_OVER" else "under", line=line, price=price, player=player,
                                 player_key=C.norm_player(player), stat=stat, team=player))
                continue
            if kind == "total":
                if typ not in ("OT_OVER", "OT_UNDER"):
                    continue
                sel = "over" if typ == "OT_OVER" else "under"
                rows.append(dict(base, kind="total", sel=sel, line=line, price=price, team=sel.capitalize()))
                continue
            sel = {"OT_ONE": "home", "OT_TWO": "away", "OT_CROSS": "draw"}.get(typ)
            if not sel:
                continue
            k = "moneyline3" if kind == "moneyline" and any(y.get("type") == "OT_CROSS" for y in o.get("outcomes", [])) else kind
            rows.append(dict(base, kind=k, sel=sel, line=line if k == "spread" else 0.0, price=price, team={"home": ev["home"], "away": ev["away"], "draw": "Draw"}[sel]))
    return rows, boosts


def proline(leagues, t0, horizon):
    if not KAMBI_OPERATOR:
        raise RuntimeError("KAMBI_OPERATOR is not set; run tools/probe_edge_sources.py from home to find PROLINE+'s operator code")
    rows, boosts, events = [], [], {}
    for lg in leagues:
        if lg not in KAMBI_LEAGUES:
            continue
        evs = kambi_events(lg, t0, horizon)
        events.update(evs)
        for ev in evs.values():
            d = kambi_get(f"betoffer/event/{ev['id']}.json")
            r, b = kambi_rows(ev, d.get("betOffers", []))
            rows += r
            boosts += [dict(x, book="proline", league=lg, home=ev["home"], away=ev["away"], start=ev["start"].isoformat()) for x in b]
            time.sleep(0.3)
    return rows, boosts, events


# %% BetMGM Ontario (placeholder until the probe confirms the endpoint)
def betmgm_on(leagues, t0, horizon):
    raise NotImplementedError("BetMGM Ontario: confirm the site's access id and CDS fixture call with tools/probe_edge_sources.py, then parse here")


# %% boosts
def load_boosts(path=BOOSTS_FILE):
    """Manually listed boosts. Each: {book, boosted, legs: [{league, home, away, kind, sel, line, player, stat}], note}."""
    return json.load(open(path)).get("boosts", []) if Path(path).exists() else []


def price_boost(b, refs_by_game, find_game):
    """-> dict with fair and EV, or a hand-off record when the legs share a game or cannot be found."""
    games, fairs, methods = [], [], []
    for leg in b["legs"]:
        g = find_game(leg)
        if not g:
            return dict(b, status="unmatched", reason=f"no reference event for {leg.get('away')} @ {leg.get('home')}")
        games.append(g)
        row = dict(leg, game=g, period=leg.get("period", 0), side=leg.get("side"), line=float(leg.get("line", 0.0)),
                   player_key=C.norm_player(leg["player"]) if leg.get("player") else None)
        f = fair_for(row, refs_by_game)
        if not f:
            return dict(b, status="unpriced", reason=f"no two-sided reference price for leg {leg}")
        fairs.append(f["fair"])
        methods.append(f"{f['method']} ({f['ref_book']})")
    if len(set(games)) < len(games):
        return dict(b, status="needs_agent", reason="two or more legs in the same game: needs a correlated (same-game) price")
    fair = math.prod(fairs)
    method = methods[0] if len(methods) == 1 else "legs multiplied: " + ", ".join(methods)
    start = next((e.get("start") for e in [b] if e.get("start")), None)
    return dict(b, status="priced", fair=round(fair, 4), leg_fairs=fairs, ev=round(ev(b["boosted"], fair), 4), method=method, start=start)


# %% alerts and state
def american(d):
    return f"+{round((d - 1) * 100)}" if d >= 2 else f"{round(-100 / (d - 1))}"


def start_local(iso):
    if not iso:
        return "start time unknown"
    t = datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone(TORONTO)
    return t.strftime("%a %b %-d, %-I:%M %p ET")


def alert_text(h):
    """(title, body) for one hit: book, selection, game and start, offered vs fair odds, edge and devig method."""
    book = BOOK_NAMES.get(h.get("book"), h.get("book", ""))
    pick = h.get("leg") or h.get("note") or "boost"
    offered = h.get("price", h.get("boosted"))
    title = f"{h['ev'] * 100:+.1f}% {book}: {pick}"
    body = "\n".join([
        f"{h.get('game') or h.get('game_label') or ''} · {start_local(h.get('start'))}".strip(" ·"),
        f"Offered {american(offered)} ({offered:.2f}) vs fair {american(1 / h['fair'])} ({h['fair'] * 100:.1f}%)",
        f"Edge {h['ev'] * 100:+.1f}% · devig: worst case, {h.get('method', '')}",
        "Check the price in the app before betting.",
    ])
    return title, body



def notify(title, body):
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        return False
    req = urllib.request.Request(f"{NTFY}/{topic}", data=body.encode(), headers={"Title": title[:200], "Priority": "high", "Tags": "moneybag"})
    with urllib.request.urlopen(req, timeout=15):
        return True


def fresh(items, key, state_path, t0, step=0.01):
    """Items not reported in 24 h, or whose EV rose by at least step since."""
    state = json.load(open(state_path)) if Path(state_path).exists() else {}
    out = []
    for it in items:
        k = key(it)
        prev = state.get(k)
        recent = prev and (t0 - datetime.fromisoformat(prev["at"])).total_seconds() < 86400
        if not recent or it["ev"] >= prev["ev"] + step:
            out.append(it)
            state[k] = dict(at=t0.isoformat(), ev=it["ev"])
    state = {k: v for k, v in state.items() if (t0 - datetime.fromisoformat(v["at"])).total_seconds() < 7 * 86400}
    Path(state_path).parent.mkdir(parents=True, exist_ok=True)
    json.dump(state, open(state_path, "w"), indent=1)
    return out


def append(path, rows, t0):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        for r in rows:
            f.write(json.dumps(dict(captured=t0.isoformat(), **r), default=str) + "\n")


# %% one cycle
def cycle(leagues, min_ev=MIN_EV, min_fair=0.1, rule="min", targets=("proline",), max_days=3, dry=False):
    t0 = datetime.now(timezone.utc)
    horizon = t0 + timedelta(days=max_days)
    jobs = {"pinnacle": lambda: C.pinnacle(leagues, t0, horizon, 4), "fanduel": lambda: C.fanduel(leagues, t0, horizon, 4)}
    if "proline" in targets:
        jobs["proline"] = lambda: proline(leagues, t0, horizon)
    if "betmgm" in targets:
        jobs["betmgm"] = lambda: betmgm_on(leagues, t0, horizon)
    res = {}

    def run(name):
        try:
            res[name] = jobs[name]()
        except Exception as e:  # noqa: BLE001  one source down must not stop the others
            res[name] = e

    with ThreadPoolExecutor(max_workers=len(jobs)) as ex:
        list(ex.map(run, jobs))
    status = {k: (f"{type(v).__name__}: {v}" if isinstance(v, Exception) else "ok") for k, v in res.items()}

    # target boards: key every reference row to the target event it matches
    edges, boosts_out = [], []
    for tgt in [t for t in targets if t in res and not isinstance(res[t], Exception)]:
        t_rows, t_boosts, t_events = res[tgt]
        refs = {}
        for book in ("pinnacle", "fanduel"):
            if isinstance(res.get(book), Exception):
                continue
            rows, _errs, _st, evs = res[book]
            mapping = C.match_events(t_events, evs)
            refs[book] = C.index_rows([dict(r, game=mapping[r["game"]]) for r in rows if r["game"] in mapping])
        for r in t_rows:
            f = fair_for(r, refs, rule)
            if f and f["fair"] >= min_fair:
                edges.append(dict(book=tgt, league=r["league"], game=f"{r['away']} @ {r['home']}", start=r["start"], leg=C.leg_label(r), kind=r["kind"],
                                  price=r["price"], fair=f["fair"], ev=round(ev(r["price"], f["fair"]), 4),
                                  method=f"{f['method']} ({f['ref_book']})", refs=f["by_book"]))
        boosts_out += [dict(b, status="needs_agent", reason="Kambi-tagged boost: map its legs to markets before pricing") for b in t_boosts]

    # manually listed boosts, priced against the references keyed by their own events
    manual = load_boosts()
    if manual:
        ref_rows = {}
        for book in ("pinnacle", "fanduel"):
            if not isinstance(res.get(book), Exception):
                rows, _e, _s, evs = res[book]
                ref_rows[book] = (rows, evs)
        all_events = {f"{b}:{k}": dict(v, book=b, id=f"{b}:{k}") for b, (_r, evs) in ref_rows.items() for k, v in evs.items()}
        anchor = {k: v for k, v in all_events.items() if v["book"] == "fanduel"} or all_events
        refs = {}
        for book, (rows, evs) in ref_rows.items():
            mapping = C.match_events(anchor, evs)
            refs[book] = C.index_rows([dict(r, game=mapping[r["game"]]) for r in rows if r["game"] in mapping])

        def find_game(leg):
            for k, e in anchor.items():
                if e["league"] == leg["league"] and C.team_sim(e["home"], leg["home"]) >= 0.75 and C.team_sim(e["away"], leg["away"]) >= 0.75:
                    return k
            return None

        for b in manual:
            out = price_boost(b, refs, find_game)
            leg = b["legs"][0]
            g = find_game(leg)
            out["game"] = f"{leg['away']} @ {leg['home']}"
            if g and not out.get("start"):
                out["start"] = anchor[g]["start"].isoformat()
            boosts_out.append(out)

    hits = sorted([e for e in edges if e["ev"] >= min_ev], key=lambda e: -e["ev"])
    hits += [b for b in boosts_out if b.get("status") == "priced" and b["ev"] >= min_ev]
    agent = [b for b in boosts_out if b.get("status") == "needs_agent"]
    if not dry:
        append(OUT / "edges.jsonl", hits, t0)
        append(OUT / "needs_agent.jsonl", agent, t0)
        append(OUT / "cycles.jsonl", [dict(status=status, edges=len(edges), hits=len(hits), boosts=len(boosts_out), agent=len(agent))], t0)
        new = fresh(hits, lambda h: f"{h.get('book')}|{h.get('game', h.get('note'))}|{h.get('leg', h.get('boosted'))}", OUT / "state.json", t0)
        for h in new:
            notify(*alert_text(h))
    print(f"{t0:%H:%M}Z sources {status}; {len(edges)} priced rows, {len(hits)} at or above {min_ev:+.0%}, {len(agent)} for the agent")
    for h in hits[:15]:
        title, body = alert_text(h)
        print(f"  {title} | {body.replace(chr(10), ' | ')}")
    return dict(status=status, edges=edges, hits=hits, agent=agent)


# %% command line
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--once", action="store_true", help="one cycle, then stop")
    ap.add_argument("--loop", type=float, default=5, help="minutes between cycles (default 5)")
    ap.add_argument("--leagues", default="nhl,nba,nfl", help="comma-separated: " + ",".join(KAMBI_LEAGUES))
    ap.add_argument("--targets", default="proline", help="books to scan for edges: proline, betmgm")
    ap.add_argument("--min-ev", type=float, default=MIN_EV, help="alert at or above this edge (default 0.05 = 5%%; or set EDGE_MIN_EV)")
    ap.add_argument("--min-fair", type=float, default=0.1, help="skip long shots below this fair probability")
    ap.add_argument("--rule", default="min", help="min (most conservative of FanDuel and Pinnacle), fanduel, or pinnacle")
    ap.add_argument("--dry", action="store_true", help="print only; write no files and send no alerts")
    a = ap.parse_args()
    leagues = [x.strip() for x in a.leagues.split(",") if x.strip()]
    targets = tuple(x.strip() for x in a.targets.split(",") if x.strip())
    while True:
        try:
            cycle(leagues, a.min_ev, a.min_fair, a.rule, targets, dry=a.dry)
        except Exception as e:  # noqa: BLE001
            print(f"cycle failed: {type(e).__name__}: {e}", file=sys.stderr)
        if a.once:
            break
        time.sleep(a.loop * 60)


if __name__ == "__main__":
    main()
