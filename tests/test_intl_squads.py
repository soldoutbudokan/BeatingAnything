"""Test and ODI schedule: lineups built from an announced squad before ESPN posts the XI."""
# %% imports
import dataclasses
import json
import tempfile
import unittest
from pathlib import Path

from models.intl.config import FORMATS
from models.intl.schedule import build, fill_roles, lineup, parse_summary, squad_lineup

ROOT = Path(__file__).resolve().parents[1]
PAYLOAD = json.loads((ROOT / "tests" / "fixtures" / "espn_1525671_squads.json").read_text())
FIXTURE = {"id": "1525671", "league": "24198", "fmt": "test", "date": "2026-12-17", "start_utc": "2026-12-17T08:00Z",
           "end_utc": "2026-12-22T23:59Z", "series": "England tour of South Africa 2026/27", "desc": "1st Test",
           "status": "pre", "status_text": "", "teams": ["South Africa", "England"],
           "venue_name": "The Wanderers Stadium, Johannesburg", "city": "Johannesburg", "country_raw": "South Africa",
           "seen_utc": "2026-12-10T00:00:00Z"}


# %% synthetic side


def player(pid, group="pace", bat=0.0, bowl=None, brole=None, bat_role="middle", pos=None, mix=None):
    p = {"id": pid, "name": pid.upper(), "bowl_group": group, "bat_hand": "R",
         "bat": {"role": bat_role, "pos": pos, "vs_avg": {"all": {"rv100": bat}}, "sd": {"rv100": 0.0}}}
    if brole:
        p["bowl"] = {"role": brole, "phase_mix": mix, "career": {"balls": 3000},
                     "vs_avg": {"all": {"rv_over": -bowl}}, "sd": {"rv_over": 0.0}}
    return p


def side():
    """An eleven of six batters (b5 keeps), a pace trio and a spinner, plus fringe squad members."""
    order = ["b0", "b1", "b2", "b3", "b4", "b5", "ar", "p1", "p2", "p3", "s1"]
    plan = [{"id": "ar", "nb": 10.0, "mid": 10.0, "old": 10.0}, {"id": "p1", "nb": 30.0, "mid": 20.0, "old": 20.0},
            {"id": "p2", "nb": 30.0, "mid": 20.0, "old": 20.0}, {"id": "p3", "nb": 25.0, "mid": 20.0, "old": 20.0},
            {"id": "s1", "nb": 5.0, "mid": 30.0, "old": 30.0}]
    base = {"order": order, "plan": plan, "date": "2026-10-01", "country": "South Africa", "venue": "x", "from_match": "1"}
    team = {"name": "Testland", "default": base, "last_match": "2026-10-01",
            "squad": [{"id": "x1", "usage": [0.01, 0.03, 0.03]}] +
                     [{"id": e["id"], "usage": [e[c] / 100 for c in ("nb", "mid", "old")]} for e in plan]}
    players = {f"b{k}": player(f"b{k}", bat=10.0 - k, bat_role="top", pos=k + 1) for k in range(6)}
    players.update({"ar": player("ar", bat=0.0, bowl=0.1, brole="pace_reg", pos=7),
                    "p1": player("p1", bat=-50, bowl=0.6, brole="pace_front", bat_role="tail", pos=9),
                    "p2": player("p2", bat=-50, bowl=0.4, brole="pace_front", bat_role="tail", pos=10),
                    "p3": player("p3", bat=-50, bowl=0.3, brole="pace_front", bat_role="tail", pos=11),
                    "s1": player("s1", group="spin", bat=-40, bowl=0.2, brole="spin_front", bat_role="tail", pos=11),
                    "x1": player("x1", bat=5.0, bat_role="top", pos=4),                                 # reserve batter
                    "x2": player("x2", bat=-55, bowl=0.25, brole="pace_front", bat_role="tail", pos=10,
                                 mix=[0.6, 0.4, 0.0]),                                                    # new-ball seamer
                    "x3": player("x3", bat=-55, bowl=-0.5, brole="pace_front", bat_role="tail", pos=11),  # weaker seamer
                    "s2": player("s2", group="spin", bat=-45, bowl=0.1, brole="spin_front", bat_role="tail", pos=10)})
    ids = {f"c{p}": p for p in players}
    pos = {"b5": "WBT", "ar": "AR", "x1": "BT", "p1": "BL", "p2": "BL", "p3": "BL", "s1": "BL", "x2": "BL", "x3": "BL", "s2": "BL"}
    entry = lambda p: {"cricinfo": f"c{p}", "name": p.upper(), "pos": pos.get(p, "TBT"), "keeper": False}
    return team, base, players, ids, entry


def shares_ok(tc, plan, cols=("nb", "mid", "old")):
    for c in cols:
        tc.assertAlmostEqual(sum(e[c] for e in plan), 100.0, delta=0.3)


# %% tests


class SquadLineups(unittest.TestCase):
    def test_only_squad_members_and_like_for_like_replacements(self):
        team, base, players, ids, entry = side()
        squad = [entry(p) for p in ["b0", "b1", "b2", "b4", "b5", "ar", "p1", "p3", "s1", "x1", "x2", "x3", "s2"]]  # b3, p2 out
        lu = squad_lineup(FORMATS["test"], team, base, squad, ids, players)
        self.assertEqual(len(lu["order"]), 11)
        self.assertEqual(len(set(lu["order"])), 11)
        self.assertTrue(set(lu["order"]) <= {ids[s["cricinfo"]] for s in squad})
        self.assertEqual({c["out"]: c["in"] for c in lu["changes"]}, {"p2": "x2", "b3": "x1"})
        self.assertIn("b5", lu["order"])                                   # the keeper stays
        self.assertEqual(lu["order"].index("x1"), 3)                      # replacement batter bats where he usually does
        shares_ok(self, lu["plan"])
        x2 = next(e for e in lu["plan"] if e["id"] == "x2")
        self.assertGreater(x2["nb"], x2["old"])                           # new-ball bowler, by his own phase mix
        self.assertEqual(lu["method"], "squad")
        self.assertIn("2 changes", lu["source"])

    def test_spinner_replaced_by_spinner_and_close_calls_get_an_alternate(self):
        team, base, players, ids, entry = side()
        squad = [entry(p) for p in ["b0", "b1", "b2", "b3", "b4", "b5", "ar", "p1", "p2", "p3", "x2", "x3", "s2"]]  # s1 out
        lu = squad_lineup(FORMATS["test"], team, base, squad, ids, players)
        self.assertEqual(lu["changes"][0]["in"], "s2")
        self.assertEqual(lu["alternates"], [])                            # no second spinner: no alternate
        players["x3"]["bowl"]["vs_avg"]["all"]["rv_over"] = -0.2           # two seamers 0.05 apart for p2's place
        squad = [entry(p) for p in ["b0", "b1", "b2", "b3", "b4", "b5", "ar", "p1", "p3", "s1", "x2", "x3", "s2"]]
        lu = squad_lineup(FORMATS["test"], team, base, squad, ids, players)
        self.assertEqual(len(lu["alternates"]), 1)
        alt = lu["alternates"][0]
        self.assertEqual((alt["out"], alt["in"]), ("x2", "x3"))
        self.assertTrue(0 < alt["weight"] <= 0.5)
        self.assertIn("x3", alt["lineup"]["order"])
        self.assertNotIn("x2", alt["lineup"]["order"])
        shares_ok(self, alt["lineup"]["plan"])

    def test_alternative_eleven_has_eleven_men(self):
        """The runner-up for one place may be the pick for the next: he is then no alternative, and nobody plays twice."""
        team, base, players, ids, entry = side()
        for p, v in (("y1", 1.00), ("y2", 0.99), ("y3", 0.98)):
            players[p] = player(p, "pace", bat=-3.0, bowl=v, brole="pace_front", bat_role="tail")
            ids["c" + p] = p
        squad = [entry(p) for p in ["b0", "b1", "b2", "b3", "b4", "b5", "ar", "p1", "s1"]]   # p2 and p3 out
        new = [{"cricinfo": "c" + p, "name": p, "pos": "BL", "keeper": False} for p in ("y1", "y2", "y3")]
        lu = squad_lineup(FORMATS["test"], team, base, squad + new, ids, players)
        self.assertEqual({c["in"] for c in lu["changes"]}, {"y1", "y2"})
        self.assertEqual((lu["alternates"][0]["out"], lu["alternates"][0]["in"]), ("y2", "y3"))
        for x in (lu, lu["alternates"][0]["lineup"]):
            self.assertEqual(len(set(x["order"])), 11)
        lu = squad_lineup(FORMATS["test"], team, base, squad + new[:2], ids, players)          # nobody left over
        self.assertEqual(lu["alternates"], [])

    def test_unrated_men_of_the_last_eleven_get_roles(self):
        team, base, players, ids, entry = side()
        rated = {"bat": set(base["order"]) - {"b1", "s1"}, "bowl": set(base["order"]) - {"s1", "b2"}}
        lu = {"order": base["order"], "plan": base["plan"], "roles": {}}
        fill_roles(FORMATS["test"], lu, players, rated)
        self.assertEqual(set(lu["roles"]), {"b1", "s1"})                   # b2 lacks only a bowling rating and does not bowl
        self.assertEqual(lu["roles"]["b1"]["bat"], "open")
        self.assertEqual((lu["roles"]["s1"]["bat"], lu["roles"]["s1"]["bowl"]), ("eleven", "spin_front"))

    def test_unrated_squad_member_gets_the_role_prior(self):
        team, base, players, ids, entry = side()
        squad = [entry(p) for p in ["b0", "b1", "b2", "b3", "b4", "b5", "ar", "p1", "p2", "p3"]]   # s1 out, no rated spinner
        squad.append({"cricinfo": "999", "name": "New Spinner", "pos": "BL", "keeper": False})
        lu = squad_lineup(FORMATS["test"], team, base, squad, ids, players)
        self.assertIn("espn:999", lu["order"])
        self.assertEqual(lu["roles"]["espn:999"]["bowl"], "spin_front")
        self.assertEqual(lu["names"]["espn:999"], "New Spinner")
        self.assertIn("espn:999", [e["id"] for e in lu["plan"]])
        shares_ok(self, lu["plan"])

    def test_keeper_is_kept_in_the_side(self):
        team, base, players, ids, entry = side()
        squad = [entry(p) for p in ["b0", "b1", "b2", "b3", "b4", "ar", "p1", "p2", "p3", "s1", "x1"]]   # b5 (keeper) out
        squad.append({"cricinfo": "cgk", "name": "Gloves", "pos": "WBT", "keeper": True})
        lu = squad_lineup(FORMATS["test"], team, base, squad, ids, players)
        self.assertIn("espn:cgk", lu["order"])
        self.assertNotIn("x1", lu["order"])                                # the better batter, but not a keeper

    def test_odi_plan_covers_the_fifty_overs(self):
        """Whole overs that fill 10, 30 and 10 where the plan is the list of overs; usual overs, to a tenth, where the captain chooses."""
        team, base, players, ids, entry = side()
        base = dict(base, plan=[{"id": p, "pp": 2, "mid": 6, "death": 2} for p in ("ar", "p1", "p2", "p3", "s1")])
        squad = [entry(p) for p in ["b0", "b1", "b2", "b3", "b4", "b5", "ar", "p1", "p3", "s1", "x2", "x3"]]
        for captain, off in ((False, 0), (True, 0.3)):
            lu = squad_lineup(dataclasses.replace(FORMATS["odi"], captain=captain), team, base, squad, ids, players)
            for k, n in (("pp", 10), ("mid", 30), ("death", 10)):
                self.assertAlmostEqual(sum(e[k] for e in lu["plan"]), n, delta=off + 1e-9)
            self.assertTrue(all(e["pp"] + e["mid"] + e["death"] <= 10 + off for e in lu["plan"]))
            self.assertIn("x2", [e["id"] for e in lu["plan"]])

    def test_announced_xi_and_no_squad_are_unchanged(self):
        team, base, players, ids, entry = side()
        fmt = FORMATS["test"]
        plain = lineup(fmt, team, "2026-10-09", None, ids)
        self.assertEqual((plain["order"], plain["plan"], plain["method"]), (base["order"], base["plan"], "last XI"))
        self.assertEqual(lineup(fmt, team, "2026-10-09", None, ids, None, players), plain)
        squad = [entry(p) for p in ["b0", "b1", "b2", "b4", "b5", "ar", "p1", "p3", "s1", "x1", "x2", "x3"]]
        ann = [{"cricinfo": f"c{p}", "name": p, "pos": "Batter"} for p in base["order"]]
        with_squad = lineup(fmt, team, "2026-10-09", ann, ids, squad, players)
        self.assertEqual(with_squad, lineup(fmt, team, "2026-10-09", ann, ids))
        self.assertEqual(with_squad["method"], "announced XI")
        short = squad[:9]
        self.assertEqual(lineup(fmt, team, "2026-10-09", None, ids, short, players)["method"], "last XI")


class SavedPayload(unittest.TestCase):
    """The saved ESPN summary for South Africa v England (squads posted, no XI) against the published Test exports."""

    def test_summary_parsing(self):
        a = parse_summary(PAYLOAD)
        self.assertEqual(a["xi"], {})
        self.assertEqual(len(a["squad"]["England"]), 14)
        self.assertEqual(len(a["squad"]["South Africa"]), 16)
        self.assertNotIn("Josh Tongue", [p["name"] for p in a["squad"]["England"]])
        self.assertTrue(any(p["keeper"] for p in a["squad"]["South Africa"]))

    @unittest.skipUnless((FORMATS["test"].export / "players.json").exists(), "published Test exports not present")
    def test_build_picks_from_the_squads(self):
        ex = FORMATS["test"].export
        ids = json.loads((ex / "ids.json").read_text())["cricinfo"]
        squads = parse_summary(PAYLOAD)["squad"]
        with tempfile.TemporaryDirectory() as td:
            out = build("test", [FIXTURE], sim=False, out_dir=td, fetch=lambda fx: parse_summary(PAYLOAD))
            self.assertTrue((Path(td) / "schedule.json").exists())
            old = build("test", [FIXTURE], sim=False, squads=False, out_dir=td, fetch=lambda fx: parse_summary(PAYLOAD))
        r, r0 = out["fixtures"][0], old["fixtures"][0]
        self.assertEqual((r["A"], r["B"]), ("South Africa", "England"))
        for s in ("A", "B"):
            lu, team = r["lineups"][s], r[s]
            allowed = {ids.get(p["cricinfo"]) or "espn:" + p["cricinfo"] for p in squads[team]}
            wk = {ids.get(p["cricinfo"]) or "espn:" + p["cricinfo"] for p in squads[team] if p["pos"] == "WBT"}
            self.assertEqual(lu["method"], "squad")
            self.assertEqual(len(lu["order"]), 11)
            self.assertEqual(len(set(lu["order"])), 11)
            self.assertTrue(set(lu["order"]) <= allowed)
            self.assertTrue(set(lu["order"]) & wk)
            shares_ok(self, lu["plan"])
            self.assertTrue(all(e["id"] in lu["order"] for e in lu["plan"]))
            self.assertEqual({c["out"] for c in lu["changes"]}, set(r0["lineups"][s]["order"]) - allowed)
            self.assertTrue(all("lineup" not in a for a in lu["alternates"]))   # alternate XIs are simulated, not stored
            self.assertIn(r0["lineups"][s]["method"], ("last XI", "usual XI"))
        tongue = ids.get("857975")   # ruled out on December 8 and absent from the squad
        if tongue in r0["lineups"]["B"]["order"]:
            self.assertIn(tongue, {c["out"] for c in r["lineups"]["B"]["changes"]})


if __name__ == "__main__":
    unittest.main()
