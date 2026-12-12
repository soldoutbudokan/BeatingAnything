"""Weather stream W1 (observed weather, climatology, time-lost model) on synthetic data."""
import gzip
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from models.intl.weather import climatology as cl
from models.intl.weather import observed as ob
from models.intl.weather import timelost as tl
from models.intl.weather.cond import CURVES
from models.intl.weather.schema import GROUNDS


def synth_isd(path):
    """Two local days in Kolkata (UTC+5:30): day 1 rain reported 10:00-12:59 local, day 2 dry, 3-hourly cumulative
    rain amounts from 03 UTC as Indian synops report them, and hourly reports."""
    rows = []
    for h in pd.date_range("2020-06-01 00:00", "2020-06-02 23:00", freq="h", tz="UTC"):
        loc = h.tz_convert("Asia/Kolkata")
        mw = "61,1" if (loc.day == 1 and 10 <= loc.hour < 13) else ""
        aa = ""
        if h.hour in (6, 9, 12) and h.day == 1:
            aa = f"{h.hour - 3:02d},{[0, 40, 60, 60][h.hour // 3 - 1]:04d},9,1"       # 4 mm by 09Z, 6 mm by 12Z
        rows.append({"STATION": "1", "DATE": h.strftime("%Y-%m-%dT%H:%M:%S"), "REPORT_TYPE": "FM-12", "AA1": aa, "MW1": mw,
                     "GF1": "04,99,1,99,9,99,9,99999,9,99,9,99,9"})
    d = pd.DataFrame(rows)
    path.write_bytes(gzip.compress(d.to_csv(index=False).encode()))


class TestObserved(unittest.TestCase):
    def test_cumulative_rain_is_differenced(self):
        t = pd.to_datetime(["2020-06-01 06:00", "2020-06-01 09:00", "2020-06-01 12:00"], utc=True)
        d = pd.DataFrame({"t": t, "AA1": ["03,0000,9,1", "06,0040,9,1", "09,0060,9,1"], "AA2": pd.NA, "AA3": pd.NA, "AA4": pd.NA})
        r = ob.rain_records(d)
        self.assertEqual(sorted(np.round(r["mm"], 6)), [0.0, 2.0, 4.0])
        h = ob.hourly_rain(r)
        self.assertAlmostEqual(h["mm"].sum(), 6.0)
        self.assertEqual(set(h["h"]), {3})

    def test_shortest_interval_fills_first(self):
        r = pd.DataFrame({"start": pd.to_datetime(["2020-01-01 00:00", "2020-01-01 00:00"], utc=True),
                          "end": pd.to_datetime(["2020-01-01 01:00", "2020-01-01 06:00"], utc=True), "mm": [1.0, 12.0]})
        h = ob.hourly_rain(r)
        self.assertAlmostEqual(h["mm"].iloc[0], 1.0)
        self.assertEqual(len(h), 1)          # the 6-hour total overlaps a filled hour, so it is not spread

    def test_station_days_local_window(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x.csv.gz"
            synth_isd(p)
            d = ob.station_days([p], "Asia/Kolkata", "x").set_index("date_local")
        self.assertAlmostEqual(d.loc["2020-06-01", "wet_hours_play"], 3.0)
        self.assertAlmostEqual(d.loc["2020-06-02", "wet_hours_play"], 0.0)
        self.assertAlmostEqual(d.loc["2020-06-01", "cloud_play"], 0.5)


class TestClimatology(unittest.TestCase):
    @unittest.skipUnless(GROUNDS.exists(), "tracked grounds table missing")
    def test_markov_shares(self):
        rng = np.random.default_rng(0)
        days = pd.date_range("2001-01-01", "2010-12-31", freq="D")
        wet = np.zeros(len(days), bool)
        for k in range(1, len(days)):                  # persistent: wet after wet 0.7, after dry 0.1
            wet[k] = rng.random() < (0.7 if wet[k - 1] else 0.1)
        g = pd.DataFrame({"venue": "waca", "date_local": days.strftime("%Y-%m-%d"),
                          "rain_24h_mm": np.where(wet, 5.0, 0.0), "wet_hours_play": np.where(wet, rng.uniform(1, 9, len(days)), 0.0)})
        t = cl.clim_table(g)
        r = t[t["venue"] == "waca"]
        self.assertAlmostEqual(r["p_ww"].mean(), 0.7, delta=0.05)
        self.assertAlmostEqual(r["p_wd"].mean(), 0.1, delta=0.03)
        self.assertAlmostEqual(r["p_wet"].mean(), 0.25, delta=0.04)
        self.assertEqual(len(r), 24)
        self.assertEqual(set(t["venue"]), set(pd.read_csv(GROUNDS)["venue"]))   # every ground gets rows

    def test_period_of(self):
        self.assertEqual(cl.period_of("2026-12-17"), 24)
        self.assertEqual(cl.period_of("2026-01-02"), 1)


def toy_model(alpha=10.0):
    S0 = np.where(tl.GRID0 < 420, 1.0, 0.0)            # A0 = 420 always
    clim = pd.DataFrame([dict({"venue": "v", "country": "X", "period": k, "doy": d, "p_wet": 0.3, "p_wd": 0.2, "p_ww": 0.6,
                               "wet_hours": 1.0, "rain_day": 0.3}, **{c: 3.0 for c in cl.QCOLS})
                         for k, d in enumerate(cl.POINTS, 1)])
    wfr = pd.DataFrame({"country": "_pooled", "bin": range(6), "w": [0, 0.5, 1, 2, 4, 6]})
    return tl.Model(alpha, S0, None, clim, wfr)


class TestTimeLost(unittest.TestCase):
    def test_shift(self):
        m = toy_model()
        S = tl.shift_mix(m.S0, [30])
        self.assertEqual(int((S > 0.5).sum()), 390)    # A = 420 - 30

    def test_observed_quantiles(self):
        m = toy_model()
        days = [{"kind": "observed", "date_local": f"2020-01-0{k + 1}", "wet_hours_play": w} for k, w in enumerate([0, 2, 0, 1, 0])]
        q, info = tl.quantiles(days, "X", "v", model=m)
        self.assertEqual(len(q), 40)
        self.assertEqual(set(q), {390})
        self.assertAlmostEqual(info["mean_wet_hours"], 3.0)

    def test_climatology_wetter_is_shorter(self):
        m = toy_model()
        days = [{"kind": "climatology", "date_local": f"2020-01-0{k + 1}"} for k in range(5)]
        q_dry, _ = tl.quantiles(days, "X", "v", model=toy_model(alpha=0.0))
        q, info = tl.quantiles(days, "X", "v", model=m)
        self.assertEqual(set(q_dry), {420})
        self.assertTrue(np.all(np.diff(q) >= 0) and np.median(q) < 420 and min(q) < 400)
        # stationary wet share of the chain: 0.2 / (1 - 0.6 + 0.2) = 1/3 after day 1 (0.3)
        self.assertAlmostEqual(info["p_dry"], 0.7 * 0.8 ** 4, delta=0.05)

    def test_forecast_days_mix(self):
        m = toy_model()
        dry = [{"kind": "forecast", "date_local": f"2020-01-0{k + 1}", "rain_24h_mm": 0.0, "lead_days": 1.0} for k in range(5)]
        wet = [dict(d, rain_24h_mm=30.0) for d in dry]
        q_dry, _ = tl.quantiles(dry, "X", "v", model=m)
        q_wet, _ = tl.quantiles(wet, "X", "v", model=m)
        self.assertGreater(np.mean(q_dry), np.mean(q_wet))

    def test_fit_recovers_alpha(self):
        rng = np.random.default_rng(3)
        n = 3000
        W5 = rng.gamma(0.6, 5.0, n)
        A = np.minimum(450, rng.integers(400, 451, n) - np.round(12 * W5)).astype(int)
        N = rng.integers(150, 500, n)
        train = pd.DataFrame({"T": np.clip(np.minimum(A, N), 1, 450), "draw": N > A, "W5": W5, "country": "X",
                              "year": rng.integers(2010, 2020, n)})
        self.assertIn(tl.fit_alpha(train), (10.0, 12.0, 15.0))


class TestCond(unittest.TestCase):
    """The conditional curves (cond.py) on synthetic Tests: each wet hour costs 12 overs, give or take."""

    @classmethod
    def setUpClass(cls):
        from models.intl.weather import cond
        cls.cond = cond
        rng = np.random.default_rng(3)
        n = 1500
        W5 = np.where(rng.random(n) < 0.5, 0.0, rng.gamma(1.2, 5.0, n))
        A = np.clip(445 - 12 * W5 * rng.lognormal(0, 0.4, n) - rng.exponential(8, n), 60, 450).round()
        N = rng.gamma(9, 38, n).round()
        cls.train = pd.DataFrame({"T": np.clip(np.minimum(A, N), 1, 450).astype(int), "draw": N > A, "W5": W5, "country": "X"})
        cls.C = cond.fit_curves(cls.train, 0.3)

    def test_curves_are_curves(self):
        self.assertEqual(self.C.shape, (len(self.cond.GW), 451))
        self.assertTrue((np.diff(self.C, axis=1) <= 1e-12).all())
        self.assertTrue((self.C[:, -1] == 0).all())

    def test_wetter_means_fewer_overs(self):
        med = [int(np.searchsorted(1 - self.C[j], 0.5)) for j in (0, 6, 9, 12)]          # 0, 5, 10, 18 wet hours
        self.assertTrue(all(a > b for a, b in zip(med, med[1:])), med)
        self.assertAlmostEqual(med[2], 445 - 120, delta=40)

    def test_mix_weights(self):
        w = self.cond.mix_weights([10.0])
        self.assertAlmostEqual(w.sum(), 1.0)
        self.assertAlmostEqual(w[list(self.cond.GW).index(10.0)], 1.0)
        self.assertAlmostEqual(self.cond.mix_weights([0.0, 500.0])[[0, -1]].sum(), 1.0)

    def test_forecast_cells(self):
        c = self.cond
        self.assertIsNone(c.fc_cell(c.FC_MAX_LEAD + 0.1, 1.0))
        self.assertIsNone(c.fc_cell(2.0, np.nan))
        self.assertEqual(c.fc_cell(1.0, 0.0), (0, 0))
        self.assertEqual(c.fc_cell(4.0, 9.0), (1, len(c.FC_BINS)))
        rng = np.random.default_rng(1)
        lead = np.r_[rng.uniform(1, 3.4, 400), rng.uniform(3.6, 5.9, 400), rng.uniform(6.1, 7.9, 10)]
        rain = np.tile([0.0, 0.2, 1.0, 3.0, 8.0], 162)
        pairs = pd.DataFrame({"date_local": "2022-01-01", "lead": lead, "rain": rain, "w": rng.poisson(rain / 2.0)})
        tab = c.fc_table(pairs)
        self.assertEqual(len(tab), 15)
        self.assertTrue(np.allclose(tab[(2, 4)], tab[(1, 4)]))                              # a thin cell borrows
        self.assertGreater(tab[(0, 4)].mean(), tab[(0, 0)].mean())
        self.assertEqual(len(c.fc_from_frame(c.fc_frame(tab))), 15)

    def test_draws_by_kind(self):
        c = self.cond
        clim = {"p_wet": 0.5, "p_ww": 0.7, "p_wd": 0.3, **{q: 2.0 for q in cl.QCOLS}}
        fct = {(0, 4): np.full(22, 6.0)}
        days = [{"kind": "observed", "w": 3.0}, {"kind": "observed", "w": np.nan},
                {"kind": "forecast", "lead_days": 2.0, "rain_play_mm": 9.0},
                {"kind": "forecast", "lead_days": 30.0, "rain_play_mm": 9.0}, {"kind": "climatology"}]
        W, used = c.draw_w5(days, [clim] * 5, fct, n=4000, seed=2)
        self.assertEqual(used, ["observed", "climatology", "forecast", "climatology", "climatology"])
        self.assertTrue((W >= 9.0 - 1e-9).all())
        self.assertGreater(W.max(), 9.5)
        W0, _ = c.draw_w5([{"kind": "observed", "w": 1.5}] * 5, [None] * 5, None, n=10)
        self.assertTrue(np.allclose(W0, 7.5))

    def test_quantiles_and_round_trip(self):
        c = self.cond
        mod = c.Model(self.C, None, None, {})
        dry = [{"kind": "observed", "date_local": f"2024-01-0{k}", "w": 0.0} for k in range(1, 6)]
        wet = [dict(d, w=4.0) for d in dry]
        qd, info = c.quantiles(dry, "X", "g", model=mod)
        qw, _ = c.quantiles(wet, "X", "g", model=mod)
        self.assertEqual(len(qd), 40)
        self.assertTrue(all(a <= b for a, b in zip(qd, qd[1:])) and max(qd) <= 450)
        self.assertGreater(np.mean(qd), np.mean(qw) + 100)
        self.assertEqual(info["used"], ["observed"] * 5)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "c.json"
            old, c.CURVES = c.CURVES, path
            try:
                c.save_model(mod)
                back = c.load_model(path, clim=pd.DataFrame(), fct={})
            finally:
                c.CURVES = old
        for a, b in zip(back.C, self.C):                         # stored every 5 overs: quantiles move by at most that
            self.assertLessEqual(np.abs(np.array(tl.to_quantiles(a)) - np.array(tl.to_quantiles(b))).max(), 5)

    def test_country_power(self):
        c = self.cond
        tr = self.train.assign(date=pd.Timestamp("2015-01-01"))
        th = c.fit_theta(self.C, tr)
        self.assertAlmostEqual(th["X"], 1.0, delta=0.2)


class TestFixture(unittest.TestCase):
    @unittest.skipUnless(CURVES.exists() and cl.CLIM.exists(), "tracked weather tables missing")
    def test_forecast_failure_falls_back(self):
        from models.intl.weather import fixture
        with mock.patch.object(fixture, "forecast", side_effect=lambda *a: ([], "climatology (forecast failed: X)")):
            q, rec = fixture.for_fixture("the wanderers stadium", "South Africa", "2026-12-17", 5.0)
        self.assertEqual(len(q), 40)
        self.assertTrue(rec["source"].startswith("climatology"))
        self.assertEqual(len(rec["days"]), 5)

    @unittest.skipUnless(CURVES.exists() and cl.CLIM.exists(), "tracked weather tables missing")
    def test_forecast_days_are_used_when_near(self):
        from models.intl.weather import fixture
        rows = [{"date_local": f"2026-12-{17 + k}", "lead_days": 1.0 + k, "rain_play_mm": 12.0, "rain_24h_mm": 20.0,
                 "issued_utc": "2026-12-16T05:00Z"} for k in range(5)]
        with mock.patch.object(fixture, "forecast", side_effect=lambda *a: (rows, "forecast+climatology")):
            qw, rec = fixture.for_fixture("the wanderers stadium", "South Africa", "2026-12-17", 1.0)
        with mock.patch.object(fixture, "forecast", side_effect=lambda *a: ([dict(r, rain_play_mm=0.0) for r in rows], "x")):
            qd, _ = fixture.for_fixture("the wanderers stadium", "South Africa", "2026-12-17", 1.0)
        self.assertEqual(rec["source"], "forecast")
        self.assertEqual([d["used"] for d in rec["days"]], ["forecast"] * 5)
        self.assertLess(np.mean(qw), np.mean(qd) - 15)
        with mock.patch.object(fixture, "forecast", side_effect=lambda *a: ([dict(r, lead_days=20.0) for r in rows], "x")):
            _, far = fixture.for_fixture("the wanderers stadium", "South Africa", "2026-12-17", 1.0)
        self.assertTrue(far["source"].startswith("climatology"))

    @unittest.skipUnless(CURVES.exists() and cl.CLIM.exists(), "tracked weather tables missing")
    def test_unknown_ground_uses_country(self):
        from models.intl.weather import fixture
        q, rec = fixture.for_fixture("no such ground", "South Africa", "2026-12-17", 400.0)
        self.assertEqual(len(q), 40)


if __name__ == "__main__":
    unittest.main()
