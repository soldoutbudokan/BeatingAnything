"""Matches of another T20 league priced by the last IPL walk-forward fit before each, the elevens known and the toss not (a one-off check of December 29,
2026: reports/cricket-sized-2026-12-29.md, fifth round). models/ipl/process.py is read with the league's name in place of the IPL's.

    python tools/cricket_other_leagues.py BBL|BPL|CPL|PSL [matches]      data/processed/ipl/leagues/<league>.parquet
"""
import sys, json, types
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
import numpy as np, pandas as pd, time
from pathlib import Path
from models.ipl import process, newmen, walkforward as wf
from models.ipl.sim import Params
L = sys.argv[1]; N = 2000; OUT = wf.PROC / "leagues"; OUT.mkdir(exist_ok=True)
src = Path(process.__file__).read_text().split('if __name__ == "__main__":')[0]
n0 = src.count('== "IPL"'); src = src.replace('== "IPL"', f'== "{L}"').replace('"IPL|" + m["year"].astype(str)', f'"{L}|" + m["season"].astype(str)')
src = src.replace('return 12 if twelve("IPL", f"{year}-04-15") else 11', 'return 11'); assert n0 >= 4 and f'"{L}|" + m["season"]' in src and "return 11\n" in src
M = types.ModuleType("proc_" + L); M.__file__ = process.__file__; exec(compile(src, "proc", "exec"), M.__dict__)
with wf.design("_t20"):
    cuts = {y: wf.cutoff(wf.ipl_matches(), y) for y in range(2015, 2027)}
    H = M.History(); H.words, H.born, H.style = newmen.words(), newmen.born(), newmen.facts(pd.read_parquet(wf.PROC / "styles.parquet"))
    ms = H.m[H.m.result.isin(["win", "tie"]) & ~H.m.reduced & (H.m.date >= cuts[2015])]; rows, P, cur, t0 = [], None, None, time.time()
    if len(sys.argv) > 2: ms = ms.iloc[:int(sys.argv[2])]
    for k, r in enumerate(ms.itertuples()):
        y = max(a for a, c in cuts.items() if c <= r.date)
        if y != cur: P, cur = Params.load(wf.params_path(y)), y; H.cov = pd.read_parquet(wf.cov_path(y))
        act = {t: v[:11] for t, v in json.loads(r.players).items()}
        if any(len(v) < 11 for v in act.values()): continue
        fc = M.forecast(P, H, r._replace(players=json.dumps(act)), "known_xi", n=N, seed=10 * k)
        if fc is None: continue
        rows.append(dict(league=L, match_id=str(r.match_id), date=r.date, fit=y, team1=r.team1, team2=r.team2, y=float(r.winner == r.team1) if r.winner else .5, bf1=float(H.bat_first.get(r.match_id) == r.team1), home=H.home.get(r.match_id), result=r.result, **fc))
        if k % 50 == 0: print(L, k, len(ms), round(time.time() - t0), flush=True)
pd.DataFrame(rows).to_parquet(OUT / f"{L}{'_try' if len(sys.argv) > 2 else ''}.parquet"); print(L, "done", len(rows), round(time.time() - t0))
