"""Upcoming men's Tests and ODIs for the Schedule sheet, with a pre-match projection for each.

Fixtures come from ESPN's public cricket scoreboard API. Each is mapped to the model's teams and grounds, given
a lineup (the announced XI once ESPN has it; before that the side's last XI if it has just played, else the eleven it has
picked most lately, with anyone left out of the announced squad replaced by a squad member for the same role) and simulated
with the same engine the browser runs. Needs only the published exports (teams.json, venues.json, ids.json,
sim_params.json), so it can run on a schedule without the model data.

Matches that ended after the last one in the data count too: their results in the Elo ratings, their elevens in the line-ups the sides are
expected to pick (models/intl/recent.py); schedule.json lists them under "since" and carries the sides and ratings they changed.
The elevens of a match being played count for the sides' next matches in the same way; its result does not exist yet.

Tests: the overs available come from the weather at the ground (models/intl/weather/fixture.py): forecast days
from models.intl.weather.live when the first day is within 16 days, the ground's climatology otherwise; each
fixture records what was used under "weather". INTL_TEST_WEATHER=0 turns this off (host country curve).
INTL_TEST_ELO_BLEND=w blends each Test's two-way price with results-only Elo at weight w (models/intl/elo_blend.py);
INTL_ODI_ELO_BLEND=w does the same for ODIs with an associate side. Unset, the projections are the simulator's alone.

Beside each projection stands what Kalshi and Polymarket quote for the match (models/intl/market/now.py); --no-market leaves it out.

Usage: python -m models.intl.schedule [odi] [test] [--days 300] [--no-sim] [--no-squads] [--no-market] [--out DIR]
"""
# %% imports
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from beating.power import get_json
from models.intl import elo_blend, recent, workload
from models.intl.config import BAT_SLOT_ROLE, FORMATS, UTC_OFFSET
from models.intl.team import balanced, elsewhere, expected_lineup, most_picked, plan_of, regulars, share_plan, with_ground
from models.ipl.ingest import canon_venue

API = "https://site.api.espn.com/apis/site/v2/sports/cricket"
NOW = lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
RAW_KEYS = ("id", "league", "fmt", "date", "start_utc", "end_utc", "series", "desc", "status", "status_text", "teams",
            "venue_name", "city", "country_raw", "seen_utc", "night")
CLASS = {"1": "test", "2": "odi"}                 # ESPN internationalClassId -> format (men's internationals)
NIGHT_MARK = "(D/N)"                              # in the description of a day-night match; far-off fixtures' start times are often made up
TEAM_ALIASES = {"USA": "United States of America", "U.S.A.": "United States of America",
                "United States": "United States of America", "UAE": "United Arab Emirates", "U.A.E.": "United Arab Emirates",
                "PNG": "Papua New Guinea", "P.N.G.": "Papua New Guinea", "Hong Kong, China": "Hong Kong"}
COUNTRY_ALIASES = {"Wales": "England", "UAE": "United Arab Emirates", "USA": "United States of America",
                   "United States": "United States of America", "U.S.A.": "United States of America"}
CARIBBEAN = {"Jamaica", "Barbados", "Trinidad and Tobago", "Trinidad & Tobago", "Guyana", "Antigua and Barbuda", "Antigua",
             "Saint Lucia", "St Lucia", "St. Lucia", "Grenada", "Dominica", "Saint Kitts and Nevis", "St Kitts and Nevis",
             "St. Kitts and Nevis", "Saint Vincent and the Grenadines", "St Vincent and the Grenadines", "St Vincent"}
SIMS = {"test": 6000, "odi": 10000}
SQUAD_DAYS = 21      # read the announced squad for fixtures starting within this many days (XIs come ~3 days out)


def local_date(start_utc, country, fallback):
    """First day of the match on the ground's own calendar."""
    try:
        t = datetime.fromisoformat(start_utc.replace("Z", "+00:00")) + timedelta(hours=UTC_OFFSET.get(country, 0))
        return t.strftime("%Y-%m-%d")
    except (AttributeError, ValueError):
        return fallback


def get(url, tries=3):
    """One HTTP client for every ESPN call in the repo (beating.power.get_json: gzip, retries on 429 / 5xx)."""
    try:
        out = get_json(url, tries=tries)
    except Exception as e:  # noqa: BLE001 (reported by the caller, which skips that date or match)
        raise RuntimeError(f"fetch failed: {url}: {e}") from e
    if out is None:
        raise RuntimeError(f"fetch failed: {url}: 404")
    return out


def norm_country(c):
    c = (c or "").strip()
    if c in CARIBBEAN:
        return "West Indies"
    return COUNTRY_ALIASES.get(c, c)


def norm_team(t):
    t = (t or "").strip()
    return TEAM_ALIASES.get(t, t)


# %% fetch


def discover(today, days, back=0):
    """Series (ESPN leagues) with men's Tests or ODIs between today - back and today + days."""
    leagues = {}
    for off in range(-back, days + 1, 3):
        d = (today + timedelta(days=off)).strftime("%Y%m%d")
        panel = None
        for attempt in range(2):   # the feed fails in bursts: one slow retry, then the neighbouring dates cover the gap
            try:
                panel = get(f"{API}/scorepanel?dates={d}")
                break
            except RuntimeError as e:
                print("warn:", e)
                time.sleep(5)
        if panel is None:
            continue
        for s in panel.get("scores", []):
            lg = (s.get("leagues") or [{}])[0]
            for ev in s.get("events", []):
                cl = ((ev.get("competitions") or [{}])[0].get("class") or {})
                if cl.get("internationalClassId") in CLASS and lg.get("id"):
                    leagues[lg["id"]] = {"id": lg["id"], "name": lg.get("name"), "calendar": [c[:10] for c in lg.get("calendar", [])]}
        time.sleep(0.15)
    return leagues


def fixtures_of(lg, today, days, back=0):
    """Walk a series calendar, one request per match (a Test's later days are skipped)."""
    out, skip_until = {}, None
    lo, hi = today - timedelta(days=max(5, back)), today + timedelta(days=days)
    for ds in lg["calendar"]:
        day = datetime.strptime(ds, "%Y-%m-%d").date()
        if day < lo or day > hi or (skip_until and day <= skip_until):
            continue
        sb = None
        for attempt in range(2):   # ESPN answers 502 in bursts: one slow retry before giving the date up
            try:
                sb = get(f"{API}/{lg['id']}/scoreboard?dates={ds.replace('-', '')}")
                break
            except RuntimeError as e:
                print("warn:", e)
                time.sleep(8)
        if sb is None:
            continue
        evs = sb.get("events", [])
        for ev in evs:
            comp = (ev.get("competitions") or [{}])[0]
            cl = comp.get("class") or {}
            fmt = CLASS.get(cl.get("internationalClassId"))
            if not fmt or ev["id"] in out:
                continue
            teams = sorted(comp.get("competitors", []), key=lambda c: c.get("order", 0))
            if len(teams) != 2:
                continue
            ven = comp.get("venue") or {}
            st = (comp.get("status") or {}).get("type") or {}
            out[ev["id"]] = {
                "id": ev["id"], "league": lg["id"], "fmt": fmt, "date": ds, "start_utc": ev.get("date"), "end_utc": ev.get("endDate"),
                "series": lg.get("name"), "desc": comp.get("description") or "", "status": st.get("state", "pre"),
                "status_text": (comp.get("status") or {}).get("summary") or st.get("detail") or "",
                "teams": [norm_team(t["team"].get("displayName")) for t in teams],
                "winner": next((norm_team(t["team"].get("displayName")) for t in teams if str(t.get("winner")).lower() == "true"), None),
                "venue_name": ven.get("fullName") or "", "city": (ven.get("address") or {}).get("city") or "",
                "country_raw": (ven.get("address") or {}).get("country") or "", "seen_utc": NOW(),
                "night": NIGHT_MARK in (ev.get("description") or ""),
            }
        if len(evs) == 1 and (((evs[0].get("competitions") or [{}])[0].get("class") or {}).get("internationalClassId") == "1"):
            skip_until = day + timedelta(days=4)
        time.sleep(0.15)
    return out


def announced(fx):
    """Playing XIs, squads and the toss from the match summary; {} when the fetch fails."""
    try:
        s = get(f"{API}/{fx['league']}/summary?event={fx['id']}", tries=2)
    except RuntimeError:
        return {}
    return parse_summary(s)


def parse_summary(s):
    """Playing XIs (cricinfo ids, scorecard order), announced squads and the toss from an ESPN match summary."""
    out = {"xi": {}, "squad": squads_of(s)}
    for r in s.get("rosters", []):
        name = norm_team((r.get("team") or {}).get("displayName"))
        xi = [{"cricinfo": str((p.get("athlete") or {}).get("id")), "name": (p.get("athlete") or {}).get("displayName"),
               "pos": ((p.get("position") or {}).get("name") or "")} for p in r.get("roster", []) if p.get("starter", True)]
        if len(xi) >= 11:
            out["xi"][name] = xi[:11]
    for n in s.get("notes", []):
        if n.get("type") == "toss" and n.get("text"):
            m = re.match(r"\s*(.+?)\s*,\s*elected to (bat|field)", n["text"])
            if m:
                out["toss"] = {"winner": norm_team(m.group(1)), "decision": m.group(2)}
    return out


def squads_of(s):
    """{team: [{cricinfo, name, pos, keeper}]} from the summary's squads block. ESPN lists only the current squad:
    a withdrawn player is dropped from the list (the reason is in the news items), not flagged."""
    out = {}
    for t in s.get("squads") or []:
        name = norm_team((t.get("team") or {}).get("displayName"))
        sq = [{"cricinfo": str(a.get("id")), "name": a.get("displayName") or a.get("name"),
               "pos": ((a.get("position") or {}).get("abbreviation") or ""), "keeper": bool(a.get("keeper"))}
              for a in t.get("athletes") or [] if a.get("id")]
        if name and len(sq) >= 11:
            out[name] = sq
    return out


# %% map to the model


def venue_index(venues):
    by_id = {v["venue"]: v for v in venues}
    by_city = {}
    for v in sorted(venues, key=lambda v: -v["matches"]):
        if v.get("city"):
            by_city.setdefault((v["city"].lower(), v["country"]), v["venue"])
    return by_id, by_city


def map_venue(fx, by_id, by_city, country):
    vid = canon_venue(fx["venue_name"], fx["city"])
    if vid in by_id:
        return vid
    head = canon_venue(fx["venue_name"].split(",")[0], fx["city"])
    if head in by_id:
        return head
    return by_city.get((fx["city"].lower(), country))


def sides(fx, by_id, by_city):
    """A fixture on the model's terms: (the side at home, or the first named; the other; the country; the ground or None)."""
    a, b = fx["teams"]
    country = norm_country(fx["country_raw"])
    vid = map_venue(fx, by_id, by_city, country)
    if vid and not country:
        country = by_id[vid]["country"]
    return (b, a, country, vid) if b == country else (a, b, country, vid)


def usual_bowling(fmt, team, xi, players=None, work=None, sheet=None, spin=None):
    """{man: [3]}: what every man of an XI in batting order usually bowls. For the side, from its squad in teams.json; for one it has not
    picked lately, what his record in all cricket points to (players.json, or work, {id: [work, matches]}, for men without a rating); for
    one with no record, what goes with his place in the order, or with the place that the team sheet's word for him stands for (sheet)."""
    use, q = {s["id"]: s["usage"] for s in team["squad"] if s.get("usage")}, {}
    for k, p in enumerate(xi):
        q[p] = use.get(p) or ((players or {}).get(p) or {}).get("usage")
        if q[p] is None:
            done = (work or {}).get(p, (0.0, 0))
            place = (sheet or {}).get(p, k + 1) if not done[1] else k + 1
            q[p] = workload.expected(done, place, bool(spin and spin(p)), fmt.key).tolist()
    return q


def plan_on_ground(plan, spin, factors, region, home):
    """A Test plan [{id, nb, mid, old}] with spin moved to what sides bowl in that part of the world (team.with_ground)."""
    if not plan or not factors:
        return plan
    q = with_ground({e["id"]: [e["nb"], e["mid"], e["old"]] for e in plan}, spin, factors, region, home)
    return share_plan({p: [x / 100.0 for x in u] for p, u in q.items()})


# %% men the model has no rating for

FACTS = {}   # cricinfo id -> facts from ESPN's player page: one request a man a run


def facts(cricinfo):
    """Batting hand, pace or spin, and bowling subtype from a man's ESPN page (models/intl/players_espn.py); {} without an answer."""
    if cricinfo not in FACTS:
        from models.intl import players_espn
        try:
            FACTS[cricinfo] = {k: v for k, v in players_espn.coded(players_espn.parse(players_espn.fetch(cricinfo, tries=2))).items() if v}
        except (OSError, ValueError, KeyError) as e:   # URLError and time-outs are OSErrors
            print("warn: no player page for", cricinfo, type(e).__name__)
            FACTS[cricinfo] = {}
    return FACTS[cricinfo]


# %% lineups from the announced squad

ESPN_SLOT = {"OBT": 0, "TBT": 2, "BT": 3, "MBT": 4, "WBT": 5, "AR": 6, "BLA": 7, "BL": 9}
BAT_POS, BOWL_POS = {"OBT", "TBT", "BT", "MBT", "WBT", "AR"}, {"BL", "BLA", "AR"}
FRONT_BOWL = {"pace_front", "pace_reg", "spin_front", "spin_reg"}
BOWLER_LOAD = {"test": 8.0, "odi": 4.0}      # mean % of the overs (Test) or overs (ODI) that make a bowler's place
CLOSE = {"bowl": 0.4, "bat": 10.0}           # selection-score gap under which the pick is a toss-up
UNRATED = {"bowl": -0.75, "bat": -10.0}      # selection score for a squad member the model has no rating for
POS_INNS = 10.0                              # innings of record at which his usual batting place gets half the weight
MIX_BALLS = 1500.0                           # balls of record at which a bowler's own phase mix gets half the weight
PLAN_COLS = {"test": ("nb", "mid", "old"), "odi": ("pp", "mid", "death")}
PHASE_OVERS = {"test": (20 / 80, 35 / 80, 25 / 80), "odi": (1.0, 1.0, 1.0)}   # plan entry -> overs per phase
TYPE_MIX = {"test": {"pace": (0.325, 0.394, 0.281), "spin": (0.074, 0.558, 0.368)},   # share of a bowler's overs by
            "odi": {"pace": (0.25, 0.5, 0.25), "spin": (0.05, 0.85, 0.10)}}          # phase when he has no record
REAL_SUBS = {"pace_R", "pace_L", "OB", "LB", "SLA", "SLW"}   # bowling subtypes the fit rates (not the unknown types)


def known_sub(fmt, players, pid):
    """A player's own bowling subtype when the exports know it: passed to the engine as roles[id].sub, so a bowler
    without a bowling rating bowls as his real type rather than the blended one (sim_params.sub_unrated). Only for
    formats that export the unrated-bowler fix (Tests); ODI lineups are left as they were."""
    if not fmt.sub_unrated:
        return None
    st = ((players or {}).get(pid) or {}).get("bowl_subtype")
    return st if st in REAL_SUBS else None


def bat_score(p):
    """Batting value (runs per 100 balls over average, less half its error), None without a rating."""
    b = (p or {}).get("bat") or {}
    v = ((b.get("vs_avg") or {}).get("all") or {}).get("rv100")
    return None if v is None else v - 0.5 * ((b.get("sd") or {}).get("rv100") or 0.0)


def bowl_score(p):
    """Bowling value (runs an over saved against average, less half its error), None without a rating."""
    w = (p or {}).get("bowl") or {}
    v = ((w.get("vs_avg") or {}).get("all") or {}).get("rv_over")
    return None if v is None else -v - 0.5 * ((w.get("sd") or {}).get("rv_over") or 0.0)


def member(m, ids, players):
    """A squad entry with the model's view of him: id, bowling group, whether he bats / bowls / keeps."""
    pid = ids.get(m["cricinfo"]) or "espn:" + m["cricinfo"]
    p = players.get(pid) or {}
    brole = (p.get("bowl") or {}).get("role")
    return {"id": pid, "name": m.get("name") or p.get("name") or pid, "pos": m.get("pos", ""), "keeper": m.get("keeper", False),
            "group": p.get("bowl_group") if brole else None, "rated": bool(p),
            "bowler": brole in FRONT_BOWL if brole else m.get("pos") in BOWL_POS,
            "batter": m.get("pos") in BAT_POS or (p.get("bat") or {}).get("role") in ("open", "top", "middle"),
            "bat": bat_score(p), "bowl": bowl_score(p)}


def load(fmt, e):
    """Bowling load of a plan entry: mean share of the overs (Test) or overs (ODI)."""
    v = [e.get(c, 0) or 0 for c in PLAN_COLS[fmt.key]]
    return sum(v) / 3 if fmt.key == "test" else sum(v)


def rank(pool, kind):
    """Squad members for a vacant place, best first: (tier, score, member). kind is 'bat', 'pace' or 'spin'."""
    out = []
    for x in pool:
        if kind == "bat":
            tier = 0 if x["batter"] and not (x["bowler"] and x["pos"] in ("BL", "BLA")) else 1
            sc = x["bat"] if x["bat"] is not None else UNRATED["bat"]
        else:
            tier = (0 if x["group"] == kind else 1 if x["group"] is None else 2) if x["bowler"] else 3
            sc = x["bowl"] if x["bowl"] is not None else UNRATED["bowl"]
        out.append((tier, sc, x))
    return sorted(out, key=lambda t: (t[0], -t[1]))


def swap_plan(fmt, base_plan, picks, team, players):
    """Bowling plan after the changes: a new bowler takes the share of the man he replaces, spread over the ball
    phases as he usually bowls (or as his type does); a batter's replacement bowls what he usually bowls for the side."""
    cols, E = PLAN_COLS[fmt.key], PHASE_OVERS[fmt.key]
    q = {e["id"]: [float(e.get(c, 0) or 0) for c in cols] for e in base_plan}
    use = {s["id"]: s["usage"] for s in team.get("squad", []) if s.get("usage")}
    scale = 100.0 if fmt.key == "test" else 1.0
    usual = lambda p: use.get(p) or (players.get(p) or {}).get("usage")
    for v, x in picks:
        old = q.pop(v["out"], None)
        if v["kind"] == "bat" or old is None:
            u = usual(x["id"])
            if u and workload.attack({x["id"]: u}, fmt.key):
                q[x["id"]] = [scale * a for a in u]
            continue
        by_ph = [o * e for o, e in zip(old, E)]
        overs = sum(by_ph)
        # his own phase mix, shrunk toward the missing man's when they are the same type (else toward the type's)
        prior = [o / overs for o in by_ph] if overs > 0 and (x["group"] or v["kind"]) == v["kind"] else \
            TYPE_MIX[fmt.key][x["group"] or v["kind"]]
        w = (players.get(x["id"]) or {}).get("bowl") or {}
        mix, balls = w.get("phase_mix"), float((w.get("career") or {}).get("balls") or 0)
        if mix and sum(mix) > 0:
            a = balls / (balls + MIX_BALLS)
            prior = [a * m / sum(mix) + (1 - a) * p for m, p in zip(mix, prior)]
        q[x["id"]] = [overs * m / e for m, e in zip(prior, E)]
    return plan_of(fmt, {p: [a / scale for a in u] for p, u in q.items()})


def assemble(fmt, team, base, picks, players, rated):
    """Order, plan, roles and names for the last XI with `picks` [(vacancy, member)] swapped in."""
    gone = {v["out"] for v, _ in picks}
    key = {p: float(k) for k, p in enumerate(base["order"]) if p not in gone}
    for v, x in picks:
        # his usual place, shrunk toward the place he fills when his record is short (a night-watchman's 7 is not)
        b = (players.get(x["id"]) or {}).get("bat") or {}
        prior = v["slot"] if v["kind"] == "bat" else min(v["slot"], ESPN_SLOT.get(x["pos"], v["slot"]))
        n = float((b.get("career") or {}).get("inns") or 0) if b.get("pos") else 0.0
        key[x["id"]] = (n * (b["pos"] - 1) + POS_INNS * prior) / (n + POS_INNS) + 0.01 if n else prior + 0.01
    order = sorted(key, key=lambda p: key[p])
    if len(order) != 11:
        raise ValueError(f"{team.get('name')}: an eleven of {len(order)} men, {order}")
    roles, names = ({p: x for p, x in base.get(k, {}).items() if p in key} for k in ("roles", "names"))
    for v, x in picks:
        names[x["id"]] = x["name"]
        p = players.get(x["id"]) or {}
        if x["id"] in rated["bat"] and x["id"] in rated["bowl"]:
            continue
        brole = (p.get("bowl") or {}).get("role")
        if not brole:
            g = x["group"] or p.get("bowl_group") or ("pace" if v["kind"] == "bat" else v["kind"])
            brole = workload.new_role(order.index(x["id"]) + 1, g == "spin")
        r = {"bat": (p.get("bat") or {}).get("role") or BAT_SLOT_ROLE[min(order.index(x["id"]), 10)],
             "bowl": brole}
        if p.get("bat_hand") in ("L", "R"):
            r["hand"] = p["bat_hand"]
        if known_sub(fmt, players, x["id"]):
            r["sub"] = known_sub(fmt, players, x["id"])
        roles[x["id"]] = r
    return {"order": order, "plan": swap_plan(fmt, base["plan"], picks, team, players), "roles": roles, "names": names}


def squad_lineup(fmt, team, base, squad, ids, players, rated=None):
    """The expected XI, with anyone not in the announced squad replaced by the best-rated squad
    member for his place (batter, pace or spin bowler) and a keeper kept in the side. Also the closest alternative
    pick, for averaging the price over both. None when the squad is too short to use."""
    rated = rated or {"bat": set(), "bowl": set()}
    mem = {}
    for m in squad:
        x = member(m, ids, players)
        mem.setdefault(x["id"], x)
    if len(mem) < 11:
        return None
    plan = {e["id"]: e for e in base["plan"]}
    kept = [p for p in base["order"] if p in mem]
    vac = []
    for k, p in enumerate(base["order"]):
        if p in mem:
            continue
        e = plan.get(p)
        spin = str((base.get("roles") or {}).get(p, {}).get("bowl")).startswith("spin")        # of a man without a rating, who may be in the last XI
        kind = ((players.get(p) or {}).get("bowl_group") or ("spin" if spin else "pace")) if e and load(fmt, e) >= BOWLER_LOAD[fmt.key] else "bat"
        vac.append({"out": p, "slot": k, "kind": kind, "load": load(fmt, e) if e else 0.0})
    vac.sort(key=lambda v: (v["kind"] == "bat", -v["load"]))   # bowling places first, the biggest share first
    pool = [x for x in mem.values() if x["id"] not in kept]
    picks, settled = [], None
    for v in vac:
        x = rank(pool, v["kind"])[0][2]
        picks.append((v, x))
        pool.remove(x)
    why = {x["id"]: "not in the announced squad" for _, x in picks}
    # a keeper: ESPN's flagged keeper when it names one, else any wicketkeeper-batter
    flagged = [x for x in mem.values() if x["keeper"]]
    keepers = {x["id"] for x in (flagged or [x for x in mem.values() if x["pos"] == "WBT"])}
    xi = set(kept) | {x["id"] for _, x in picks}
    if keepers and not xi & keepers:
        kp = max((x for x in pool if x["id"] in keepers), key=lambda x: x["bat"] if x["bat"] is not None else UNRATED["bat"])
        bats = [i for i, (v, _) in enumerate(picks) if v["kind"] == "bat"]
        if bats:
            i = min(bats, key=lambda i: picks[i][1]["bat"] if picks[i][1]["bat"] is not None else UNRATED["bat"])
            pool.append(picks[i][1])
            picks[i], settled = (picks[i][0], kp), i
        else:   # every vacancy is a bowling place: the weakest kept batter makes way
            bs = lambda p: UNRATED["bat"] if bat_score(players.get(p)) is None else bat_score(players.get(p))
            out = min((p for p in kept if p not in plan or load(fmt, plan[p]) < BOWLER_LOAD[fmt.key]), key=bs)
            kept.remove(out)
            picks.append(({"out": out, "slot": base["order"].index(out), "kind": "bat", "load": 0.0}, kp))
            settled = len(picks) - 1
        pool.remove(kp)
        why[kp["id"]] = "keeper"
    # the runners-up come from the men left once every place is filled: one who takes a later vacancy is no alternative for an earlier one
    close, xi = [], set(kept) | {x["id"] for _, x in picks}
    for i, (v, x) in enumerate(picks):
        left = [y for y in pool if not xi & keepers or (xi - {x["id"]} | {y["id"]}) & keepers]   # nor may the only keeper make way
        if i == settled or not left:
            continue
        (tier, score, _), (tier2, score2, y) = rank([x], v["kind"])[0], rank(left, v["kind"])[0]
        lim = CLOSE["bat" if v["kind"] == "bat" else "bowl"]
        if tier2 == tier and score - score2 < lim:
            close.append(((score - score2) / lim, i, y))
    main = assemble(fmt, team, base, picks, players, rated)
    pname = lambda p: (players.get(p) or {}).get("name") or (base.get("names") or {}).get(p) or p
    changes = [{"out": v["out"], "out_name": pname(v["out"]), "in": x["id"], "in_name": x["name"], "role": v["kind"],
                "why": why.get(x["id"], "not in the announced squad")} for v, x in picks]
    src = basis(base)
    n = len(changes)
    main.update({"source": f"announced squad: {src}, " + (f"{n} change{'s' if n > 1 else ''}" if n else "all available"),
                 "method": "squad", "base_xi": {k: base.get(k) for k in ("date", "country", "venue", "from_match")},
                 "changes": changes, "squad_size": len(mem), "alternates": []})
    if close:   # the closest call only: price the XI with the runner-up too
        g, i, alt = min(close, key=lambda c: c[0])
        ap = list(picks)
        ap[i] = (ap[i][0], alt)
        lu = assemble(fmt, team, base, ap, players, rated)
        main["alternates"].append({"out": picks[i][1]["id"], "out_name": picks[i][1]["name"], "in": alt["id"],
                                   "in_name": alt["name"], "weight": round(0.5 * (1 - g), 3), "lineup": lu})
    return main


def spin_test(players, roles):
    """Function of a man's id: whether he bowls spin, from the player export, else from the role given to him."""
    def spin(p):
        g = ((players or {}).get(p) or {}).get("bowl_group")
        return g == "spin" if g else str(roles.get(p, {}).get("bowl", "")).startswith("spin")
    return spin


def basis(base):
    """What a predicted XI rests on, in words."""
    return (f"most recent XI ({base['date']}, {base['country']})" + (", with the spinners sides pick in this part of the world" if base.get("balanced") else "") if base.get("from_match")
            else f"usual XI (most picked over the side's last matches, to {base['date']})")


SHEET_PLACE = {"bowl": 11, "allround": 7}   # what a team sheet's word for a man says about his bowling, as a place in the order; others: 1


def lineup(fmt, team, date, ann, ids, squad=None, players=None, rated=None, ask=None, work=None, region=None):
    """Announced XI when the feed has one for this side; else the XI the side is expected to pick for a match on `date`
    (models/intl/team.py), changed to fit the announced squad when there is one. ask: gives the facts of a man without a
    rating from his cricinfo id (facts); region: the part of the world it is played in; work: {id: [work, matches]}, what men without a rating have bowled in all cricket (newcomers.json)."""
    base = expected_lineup(team, date, fmt.key, region)
    if ann:
        order, names, roles, sheet = [], {}, {}, {}
        for k, p in enumerate(ann):
            pid = p.get("id") or ids.get(p["cricinfo"])
            if pid is None or (rated and pid not in rated["bat"] and pid not in rated["bowl"]):   # a man we know may have no rating
                # no rating: the engine gives him the role prior plus the side's team term
                pid = pid or "espn:" + p["cricinfo"]
                x = ask(p["cricinfo"]) if ask else {}
                group = x.get("group") or (players or {}).get(pid, {}).get("bowl_group") or "pace"
                pos = p["pos"].lower()
                roles[pid] = {"bat": BAT_SLOT_ROLE[min(k, 10)], "bowl": workload.new_role(k + 1, group == "spin")}
                roles[pid].update({a: x[a] for a in ("hand", "sub") if x.get(a) and (a == "hand" or fmt.sub_unrated and x[a] in REAL_SUBS)})
                sheet[pid] = next((v for w, v in SHEET_PLACE.items() if w in pos), 1)
            elif rated and pid not in rated["bowl"]:   # rated batter only
                roles[pid] = {"bat": BAT_SLOT_ROLE[min(k, 10)], "bowl": workload.new_role(k + 1, (players or {}).get(pid, {}).get("bowl_group") == "spin")}
            if pid in roles and known_sub(fmt, players, pid):
                roles[pid]["sub"] = known_sub(fmt, players, pid)
            names[pid] = p["name"]
            order.append(pid)
        plan = plan_of(fmt, usual_bowling(fmt, team, order, players, work, sheet, spin_test(players, roles)))
        if len(plan) >= (5 if fmt.key == "odi" else 3):
            return {"order": order, "plan": plan, "roles": roles, "names": names, "source": "announced XI",
                    "method": "announced XI"}
    if squad:
        lu = squad_lineup(fmt, team, base, squad, ids, players or {}, rated)
        if lu:
            return lu
    return {"order": base["order"], "plan": base["plan"], "roles": dict(base.get("roles", {})), "names": dict(base.get("names", {})),
            "source": basis(base), "method": "last XI" if base.get("from_match") else "usual XI"}


def fill_roles(fmt, lu, players, rated):
    """Roles for the men of a line-up without a rating who have none yet, such as those of a last XI out of teams.json: by where each bats, as
    the backtest gives them (backtest/simulate.new_men), with the hand and the type of bowling known of him."""
    bowls, spin = {e["id"] for e in lu["plan"]}, spin_test(players, lu["roles"])
    for k, p in enumerate(lu["order"]):
        if p in lu["roles"] or p in rated["bat"] and (p not in bowls or p in rated["bowl"]):
            continue
        x = {"bat": BAT_SLOT_ROLE[min(k, 10)], "bowl": workload.new_role(k + 1, spin(p))}
        hand, sub = ((players or {}).get(p) or {}).get("bat_hand"), known_sub(fmt, players, p)
        lu["roles"][p] = dict(x, **({"hand": hand} if hand in ("L", "R") else {}), **({"sub": sub} if sub else {}))


def with_match(fmt, team, men, fx, country, venue, ids, players=None, rated=None, ask=None, work=None, here=None):
    """A side of teams.json once a match the data lacks counts too. men: its eleven there, from the scorecard (parse_summary). It becomes the
    side's last XI, batting where its men usually do, and one more team sheet in the count behind its usual XI. here: the part of the world it was played in."""
    who = lambda p: p.get("id") or ids.get(p["cricinfo"]) or "espn:" + p["cricinfo"]
    place = {s["id"]: s["bat_pos"] for s in team["squad"] if s.get("bat_pos")}

    def line(men, **more):
        men = [men[k] for k in sorted(range(len(men)), key=lambda k: (place.get(who(men[k]), k + 1), k))]
        x = lineup(fmt, team, fx["date"], men, ids, None, players, rated, ask, work)
        return dict({k: x[k] for k in ("order", "plan", "roles", "names")}, xi=[who(p) for p in men], date=fx["date"], **more) if x["method"] == "announced XI" else None
    last = line(men, from_match=str(fx["id"]), venue=venue, country=country)
    if last is None:
        return team
    out = dict(team, last_match=fx["date"], default=last, default_in={})
    if team.get("picked"):
        w, sheet = recent.recount(team["picked"], last["xi"]), {who(p): p for p in men}
        roles = last["roles"]
        spin = spin_test(players, roles)
        bowls = regulars(usual_bowling(fmt, team, sorted(w, key=lambda p: place.get(p, 11)), players, work, None, spin), fmt.key)
        eleven = lambda xi, **more: line([sheet.get(p) or {"id": p, "cricinfo": "", "name": ((players or {}).get(p) or {}).get("name") or p, "pos": ""} for p in xi],
                                 **(more or dict(from_match=None, venue=None, country=None)))
        most = most_picked(w, *bowls)
        there = {reg: balanced(most, w, bowls[0], spin, v, fmt.key) for reg, v in (team.get("spinners") or {}).items()}
        there = {reg: eleven(xi) for reg, xi in there.items() if set(xi) != set(most)}
        away = elsewhere(last["xi"], here, w, bowls[0], spin, team.get("spinners") or {}, fmt.key)
        out.update(default_in={reg: x for reg, x in ((reg, eleven(xi, from_match=str(fx["id"]), venue=venue, country=country, balanced=True)) for reg, xi in away.items()) if x}, picked=w, usual=eleven(most) or team["usual"], usual_in={reg: x for reg, x in there.items() if x})
    return out


# %% build


def mix_variants(r, proj, res):
    """Average the result over the XIs a close selection call allows: the main XI's price moved by each runner-up
    XI's difference times its weight. The main XI's own price is kept under xi_mix."""
    alts = [(dict(alt, side=side), res[alt["job"]]["summary"]) for side in ("A", "B")
            for alt in r["lineups"][side].get("alternates", []) if alt.get("job") in res]
    if not alts:
        return
    keys = [k for k in ("p_A", "p_B", "p_draw", "p_tie") if k in proj]
    main = {k: proj[k] for k in keys}
    for k in keys:
        proj[k] = main[k] + sum(a["weight"] * (s[k] - main[k]) for a, s in alts)
    proj["xi_mix"] = {"main": main, "variants": [dict({k: v for k, v in a.items() if k != "job"},
                                                      **{k: s[k] for k in keys}) for a, s in alts]}


def build(key, raw_fixtures, sim=True, squads=True, out_dir=None, fetch=None, quotes=None):
    """Map, line up and simulate the fixtures of one format; writes schedule.json to out_dir (default: the export).
    fetch(fx) returns the parsed summary (default: announced); squads=False ignores announced squads; quotes: the exchanges' prices for
    this format (market/now.py), None to leave the market out."""
    fmt = FORMATS[key]
    ex = fmt.export
    ask = facts if fetch is None else None       # player pages are read on a live run only
    fetch = fetch or announced
    tj = json.loads((ex / "teams.json").read_text())
    teams = {t["name"]: t for t in tj["teams"]}
    venues = json.loads((ex / "venues.json").read_text())["venues"]
    ids = json.loads((ex / "ids.json").read_text())["cricinfo"]
    sp = json.loads((ex / "sim_params.json").read_text())
    players = {p["id"]: p for p in json.loads((ex / "players.json").read_text())["players"]} if squads else {}
    rated = {"bat": set(sp["batters"]), "bowl": set(sp["bowlers"])}
    new = json.loads((ex / "newcomers.json").read_text()) if (ex / "newcomers.json").exists() else {"men": {}, "cricinfo": {}}
    ids = {**new["cricinfo"], **ids}   # men without a rating too, so that their own records can be found
    by_id, by_city = venue_index(venues)
    now = datetime.now(timezone.utc)
    rows, jobs, since, moved = [], [], [], set()
    done = recent.unseen(raw_fixtures, key, tj.get("counted"), data_to(tj))
    for fx in [*done, *recent.in_play(raw_fixtures, key)]:
        a, b, country, vid = sides(fx, by_id, by_city)
        xi = fetch(fx).get("xi", {}) if a in teams or b in teams else {}
        for t in (a, b):
            if t in teams and xi.get(t) and fx["date"] > teams[t]["last_match"]:
                teams[t] = with_match(fmt, teams[t], xi[t], fx, country, vid, ids, players, rated, ask, new.get("work"),
                                      tj.get("region_of", {}).get(country, "other"))
                moved.add(t)
        if fx["status"] != "post":
            continue
        s = recent.points(fx)
        since.append({"id": str(fx["id"]), "date": fx["date"], "A": a, "B": b, "home": "A" if a == country else None,
                      "sA": s if s is None or a == fx["teams"][0] else 1 - s, "desc": fx["desc"], "text": fx["status_text"]})
    for fx in sorted((f for f in raw_fixtures if f["fmt"] == key), key=lambda f: (f["start_utc"] or f["date"], f["id"])):
        if fx["status"] == "post":
            continue
        a, b, country, vid = sides(fx, by_id, by_city)
        fx = dict(fx, date=local_date(fx["start_utc"], country, fx["date"]))
        r = {k: fx[k] for k in ("id", "fmt", "date", "start_utc", "end_utc", "series", "desc", "status", "status_text",
                                "venue_name", "city")}
        r["raw"] = {k: fx.get(k) for k in RAW_KEYS}   # lets the next run keep this fixture if the feed drops out
        r.update({"A": a, "B": b, "country": country, "venue": vid if vid in sp["venues"] else None,
                  "home": "A" if a == country else ("B" if b == country else None),
                  "env_known": country in sp["env"], "url": f"https://www.espncricinfo.com/ci/engine/match/{fx['id']}.html"})
        missing = [t for t in (a, b) if t not in teams]
        if missing or "TBC" in (a, b) or "TBA" in (a, b):
            r.update({"modelled": False, "reason": ("Sides to be confirmed" if not missing or "TBC" in missing or "TBA" in missing
                                                    else f"No ball-by-ball data for {' or '.join(missing)}")})
            rows.append(r)
            continue
        ahead = (datetime.fromisoformat(fx["start_utc"].replace("Z", "+00:00")) - now) if fx["start_utc"] else None
        soon = fx["status"] == "in" or (ahead is not None and ahead < timedelta(days=3))
        near = soon or (squads and ahead is not None and ahead < timedelta(days=SQUAD_DAYS))
        ann = fetch(fx) if near else {}
        sq = ann.get("squad", {}) if squads else {}
        xi = ann.get("xi", {}) if soon else {}
        r["lineups"] = {s: lineup(fmt, teams[t], fx["date"], xi.get(t), ids, sq.get(t), players, rated, ask, new.get("work"),
                                   tj.get("region_of", {}).get(country, "other")) for s, t in (("A", a), ("B", b))}
        for s in "AB":
            for lu in (r["lineups"][s], *(x["lineup"] for x in r["lineups"][s].get("alternates", []))):
                fill_roles(fmt, lu, players, rated)
        if tj.get("spin_factors"):   # Tests: how much spin sides bowl in this part of the world
            for s, t in (("A", a), ("B", b)):
                for lu in (r["lineups"][s], *(x["lineup"] for x in r["lineups"][s].get("alternates", []))):
                    lu["plan"] = plan_on_ground(lu["plan"], spin_test(players, lu["roles"]), tj["spin_factors"], tj["region_of"].get(country, "other"), t == country)
        for s in "AB":   # a man without a rating is priced on his own age and his records in other cricket
            for lu in (r["lineups"][s], *(x["lineup"] for x in r["lineups"][s].get("alternates", []))):
                for pid, x in lu["roles"].items():
                    if pid in new["men"]:
                        x["own"] = new["men"][pid]
        if ann.get("toss"):
            w, dec = ann["toss"]["winner"], ann["toss"]["decision"]
            first = w if dec == "bat" else (b if w == a else a)
            r["toss"] = {"winner": w, "decision": dec, "bat_first": "A" if first == a else "B"}
        r["modelled"] = True
        spec = lambda lu, name: {"name": name, "order": lu["order"], "plan": lu["plan"], "roles": lu["roles"]}
        opts = {"venue": r["venue"], "country": country if r["env_known"] else "_default", "home": r["home"],
                "batFirst": (r.get("toss") or {}).get("bat_first"), "toss": (r.get("toss") or {}).get("decision")}
        if fx.get("night"):
            r["night"] = opts["night"] = True
        seed = int(fx["id"]) % 1000003 + 1 if str(fx["id"]).isdigit() else 1   # one seed for a fixture and its variants
        if key == "test" and os.environ.get("INTL_TEST_WEATHER", "1") != "0":
            # overs available from the weather at the ground: forecast days when near, climatology otherwise
            from models.intl.weather.fixture import for_fixture
            days_ahead = ahead.total_seconds() / 86400 if ahead is not None else None
            q, r["weather"] = for_fixture(vid, country, fx["date"], days_ahead, seed)
            if q:
                opts["availQ"] = q
        A, B = spec(r["lineups"]["A"], a), spec(r["lineups"]["B"], b)
        jobs.append({"id": fx["id"], "A": A, "B": B, "n": SIMS[key], "seed": seed, "opts": opts})
        for side, name in (("A", a), ("B", b)):   # a close selection call: the runner-up's XI as well, at half the sims
            for k, alt in enumerate(r["lineups"][side].get("alternates", [])):
                v = {"A": A, "B": B, side: spec(alt.pop("lineup"), name)}
                alt["job"] = f"{fx['id']}|{side}{k}"
                jobs.append({"id": alt["job"], "A": v["A"], "B": v["B"], "n": SIMS[key] // 2, "seed": seed, "opts": opts})
        rows.append(r)
    blend_w, elo = elo_blend.weight(key), elo_blend.load(key)
    if elo:
        elo = elo_blend.catch_up(elo, [g for g in since if g["date"] > elo["as_of"] or "counted" in elo and g["id"] not in elo["counted"]])
    if sim and jobs:
        from models.intl.simrun import run_jobs
        res = run_jobs(ex / "sim_params.json", jobs)
        if blend_w and elo is None:
            print(f"{key}: {elo_blend.ENV[key]} is set but {ex / 'elo.json'} is missing; projections are the simulator's")
        names = json.loads((ex / "ids.json").read_text())["names"]
        for r in rows:
            if r.get("modelled") and r["id"] in res:
                s = res[r["id"]]["summary"]
                proj = {k: s[k] for k in ("n", "p_A", "p_B", "p_draw", "p_tie", "match_runs", "match_sixes")}
                for side in ("A", "B"):
                    T = s[side]
                    nm = dict(names, **r["lineups"][side]["names"])
                    bats = sorted(((pid, d) for pid, d in T["players"].items() if "runs1" in d), key=lambda x: -x[1]["runs1"])[:3]
                    bowl = sorted(((pid, d) for pid, d in T["players"].items() if "wkts1" in d), key=lambda x: -x[1]["wkts1"])[:3]
                    proj[side] = {"bat_first_total": (s["first"][side] or {}).get("inn1_mean"), "t1_mean": T["t1_mean"],
                                  "t1_q": T["t1_q"], "top_bat": [{"id": p, "name": nm.get(p, p), "runs": d["runs1"], "p_top": d["p_top"]} for p, d in bats],
                                  "top_bowl": [{"id": p, "name": nm.get(p, p), "wkts": d["wkts1"], "p_top": d["p_topw"]} for p, d in bowl]}
                if key == "test":
                    proj.update({"lead1_mean": s["lead1_mean"], "overs_mean": s["overs_mean"], "day": s["day"]})
                mix_variants(r, proj, res)
                if elo and blend_w and elo_blend.applies(key, r["A"], r["B"]):
                    elo_blend.apply(proj, r["A"], r["B"], r["home"], elo, blend_w)
                r["proj"] = proj
    if quotes is not None:
        from models.intl.market.now import attach
        last = json.loads((ex / "schedule.json").read_text())["fixtures"] if (ex / "schedule.json").exists() else []
        print(f"{key}: {attach(rows, quotes, last, now)} fixtures with a market price")
    out = {"generated_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "source": "ESPN cricket scoreboard API", "fmt": key,
           "sims_per_fixture": SIMS[key] if sim else 0, "fixtures": rows, "since": since,
           "sides": {t: {k: teams[t][k] for k in ("last_match", "default", "default_in", "usual", "usual_in") if k in teams[t]} for t in sorted(moved)}}
    if elo and blend_w:   # what the Match sheet needs to blend its own prices as these are
        out["elo"] = elo_blend.for_page(elo, key, blend_w)
    dest = Path(out_dir) if out_dir else ex
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "schedule.json").write_text(json.dumps(out, separators=(",", ":")))
    print(f"{key}: schedule fixtures={len(rows)} modelled={sum(1 for r in rows if r.get('modelled'))} simulated={len(jobs) if sim else 0}")
    return out


def data_to(tj):
    """The day of the last match that teams.json holds."""
    return tj.get("data_to") or max(t["last_match"] for t in tj["teams"])


def main(argv):
    keys = [a for a in argv if a in FORMATS] or ["odi", "test"]
    days = int(argv[argv.index("--days") + 1]) if "--days" in argv else 300
    today = datetime.now(timezone.utc).date()
    first = min(recent.back_to(data_to(json.loads((FORMATS[k].export / "teams.json").read_text()))) for k in keys)
    back = min(max((today - datetime.strptime(first, "%Y-%m-%d").date()).days, 0), recent.COUNTED_DAYS)   # to the first match the data may lack
    leagues = discover(today, days, back)
    fixtures = {}
    for lg in leagues.values():
        for k, v in fixtures_of(lg, today, days, back).items():
            # a Test sits in its tour's series and in the World Test Championship: keep the tour's name
            if k not in fixtures or "Championship" in (fixtures[k]["series"] or ""):
                fixtures[k] = v
    print(f"series={len(leagues)} fixtures={len(fixtures)}")
    if not fixtures:
        raise SystemExit("no fixtures fetched: leaving the published schedule untouched")
    # a series the feed failed on this run keeps its published fixtures until they are over
    kept = 0
    for k in FORMATS:
        p = FORMATS[k].export / "schedule.json"
        if not p.exists():
            continue
        for r in json.loads(p.read_text()).get("fixtures", []):
            raw = r.get("raw")
            if not raw or str(raw["id"]) in fixtures:
                continue
            last_day = datetime.strptime(raw["date"], "%Y-%m-%d").date() + timedelta(days=5 if raw["fmt"] == "test" else 1)
            if last_day >= today:
                fixtures[str(raw["id"])] = raw
                kept += 1
    if kept:
        print(f"kept {kept} published fixtures the feed did not return this run")
    out_dir = argv[argv.index("--out") + 1] if "--out" in argv else None
    quotes = {}
    if "--no-market" not in argv:
        from models.intl.market import now as market
        quotes = market.quotes(keys)
    for k in keys:
        build(k, list(fixtures.values()), sim="--no-sim" not in argv, squads="--no-squads" not in argv,
              out_dir=(Path(out_dir) / k) if out_dir else None, quotes=quotes.get(k))


if __name__ == "__main__":
    main(sys.argv[1:])
