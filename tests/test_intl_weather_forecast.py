"""Weather forecasts (stream W2): GFS archive helpers, the numpy GRIB2 decoder, the day reduction and the live
function. Synthetic data only; no network. Checks that need eccodes or the raw archive skip when they are absent."""
import importlib.util
import struct
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import numpy as np
import pandas as pd

from models.intl.weather import gfs, gfs_reduce as red, live, live_grib
from models.intl.weather.schema import DAY_COLS, play_window_utc

HAS_ECCODES = importlib.util.find_spec("eccodes") is not None
H = 3600.0


# %% a small GRIB2 encoder for the decoder tests
class Bits:
    def __init__(self):
        self.v, self.n = 0, 0

    def put(self, x, w):
        assert 0 <= x < (1 << w) or w == 0
        self.v, self.n = (self.v << w) | x, self.n + w

    def pad(self):
        k = (-self.n) % 8
        self.put(0, k)

    def bytes(self):
        self.pad()
        return self.v.to_bytes(self.n // 8, "big") if self.n else b""


def _sm(x, nbytes):
    return ((1 << (8 * nbytes - 1)) | -x if x < 0 else x).to_bytes(nbytes, "big")


def _blen(x):
    return int(x).bit_length()


def grib2(values, ni, nj, lat0=90.0, lon0=0.0, d=1.0, dscale=1, tmpl=3, seed=0):
    """GRIB2 message with a regular lat-lon grid and simple (5.0) or complex packing with second-order spatial
    differencing (5.3), variable group lengths."""
    x = np.round(np.asarray(values, float) * 10 ** dscale).astype(np.int64)
    n = len(x)
    s1 = struct.pack(">IBHHBBBHBBBBBBB", 21, 1, 7, 0, 2, 1, 1, 2024, 1, 15, 0, 0, 0, 0, 1)
    s3 = struct.pack(">IBBIBBH", 72, 3, 0, n, 0, 0, 0) + bytes([6, 0]) + b"\0" * 4 + bytes([0]) + b"\0" * 4 + bytes([0]) \
        + b"\0" * 4 + struct.pack(">II", ni, nj) + struct.pack(">I", 0) + struct.pack(">I", 0xFFFFFFFF) \
        + _sm(int(round(lat0 * 1e6)), 4) + _sm(int(round(lon0 * 1e6)), 4) + bytes([48]) \
        + _sm(int(round((lat0 - (nj - 1) * d) * 1e6)), 4) + _sm(int(round((lon0 + (ni - 1) * d) * 1e6)), 4) \
        + struct.pack(">II", int(d * 1e6), int(d * 1e6)) + bytes([0])
    assert len(s3) == 72
    s4 = struct.pack(">IBHH", 34, 4, 0, 0) + b"\0" * 25
    ref = float(x.min()) if tmpl == 0 else 0.0
    b = Bits()
    if tmpl == 0:
        nb = max(_blen(x.max() - x.min()), 1)
        for v in x - int(ref):
            b.put(int(v), nb)
        s5 = struct.pack(">IBIH", 21, 5, n, 0) + struct.pack(">f", ref) + _sm(0, 2) + _sm(dscale, 2) + bytes([nb, 0])
    else:
        dd = np.zeros(n, np.int64)
        dd[2:] = x[2:] - 2 * x[1:-1] + x[:-2]
        mn = int(dd[2:].min())
        p = np.zeros(n, np.int64)
        p[2:] = dd[2:] - mn
        rng = np.random.default_rng(seed)
        lens = []
        while sum(lens) < n:
            lens.append(int(min(rng.integers(3, 10), n - sum(lens))))
        lens = np.array(lens)
        ng = len(lens)
        st = np.concatenate([[0], np.cumsum(lens)[:-1]])
        grefs = np.array([p[a:a + k].min() for a, k in zip(st, lens)])
        widths = np.array([_blen(p[a:a + k].max() - r) for a, k, r in zip(st, lens, grefs)])
        nb, wbits, lref = max(_blen(grefs.max()), 1), max(_blen(widths.max()), 1), 3
        lbits = max(_blen((lens[:-1] - lref).max()) if ng > 1 else 1, 1)
        ext = _sm(int(x[0]), 2) + _sm(int(x[1]), 2) + _sm(mn, 2)
        for r in grefs:
            b.put(int(r), nb)
        b.pad()
        for w in widths:
            b.put(int(w), wbits)
        b.pad()
        for k in lens:
            b.put(int(max(k - lref, 0)), lbits)
        b.pad()
        for a, k, r, w in zip(st, lens, grefs, widths):
            for v in p[a:a + k]:
                b.put(int(v - r), int(w))
        s5 = struct.pack(">IBIH", 49, 5, n, 3) + struct.pack(">f", ref) + _sm(0, 2) + _sm(dscale, 2) \
            + bytes([nb, 0, 1, 0]) + b"\xff" * 8 + struct.pack(">I", ng) + bytes([0, wbits]) \
            + struct.pack(">IB", lref, 1) + struct.pack(">I", int(lens[-1])) + bytes([lbits, 2, 2])
        assert len(s5) == 49
    data = (ext if tmpl == 3 else b"") + b.bytes()
    s6 = struct.pack(">IBB", 6, 6, 255)
    s7 = struct.pack(">IB", 5 + len(data), 7) + data
    body = s1 + s3 + s4 + s5 + s6 + s7 + b"7777"
    return b"GRIB" + b"\0\0" + bytes([0, 2]) + struct.pack(">Q", 16 + len(body)) + body


# %% decoder
class TestGrib(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(3)
        self.ni, self.nj = 12, 7
        z = rng.gamma(0.4, 3.0, self.ni * self.nj) * (rng.random(self.ni * self.nj) < 0.5)
        self.vals = np.round(z, 1)

    def test_complex_spatial_differencing(self):
        m = grib2(self.vals, self.ni, self.nj, tmpl=3)
        g, v = live_grib.unpack(m)
        np.testing.assert_allclose(v, self.vals, atol=1e-9)
        self.assertEqual((g["Ni"], g["Nj"], g["lat0"], g["lon0"], g["dlat"], g["dlon"]), (12, 7, 90.0, 0.0, -1.0, 1.0))

    def test_simple_packing(self):
        _, v = live_grib.unpack(grib2(self.vals, self.ni, self.nj, tmpl=0))
        np.testing.assert_allclose(v, self.vals, atol=1e-6)

    def test_split_messages(self):
        a, b = grib2(self.vals, self.ni, self.nj), grib2(self.vals[::-1], self.ni, self.nj, seed=5)
        ms = live_grib.messages(a + b)
        self.assertEqual(len(ms), 2)
        np.testing.assert_allclose(live_grib.unpack(ms[1])[1], self.vals[::-1], atol=1e-9)

    @unittest.skipUnless(HAS_ECCODES, "eccodes not installed")
    def test_against_eccodes(self):
        import eccodes as ec
        for t in (0, 3):
            h = ec.codes_new_from_message(grib2(self.vals, self.ni, self.nj, tmpl=t))
            ref = ec.codes_get_values(h)
            ec.codes_release(h)
            np.testing.assert_allclose(live_grib.unpack(grib2(self.vals, self.ni, self.nj, tmpl=t))[1], ref, atol=1e-6)

    @unittest.skipUnless(HAS_ECCODES and (gfs.GFS_RAW / gfs.RES).exists(), "eccodes or the raw archive absent")
    def test_archive_against_eccodes(self):
        k, worst = live_grib.check(20)
        self.assertGreater(k, 0)
        self.assertLess(worst, 1e-6)

    def test_bilinear(self):
        lat, lon = np.array([10.25, -33.9]), np.array([359.5, 151.2])
        la = 90 - np.arange(181.0)
        lo = np.arange(360.0)
        f = (2 * la[:, None] + 0.5 * lo[None, :]).ravel()
        idx, w = gfs.bilinear_weights(lat, lon, 90.0, 0.0, -1.0, 1.0, 360, 181)
        np.testing.assert_allclose(np.sum(f[idx] * w, 1)[1], 2 * -33.9 + 0.5 * 151.2, atol=1e-9)
        self.assertAlmostEqual(w.sum(1)[0], 1.0)        # wraps across 0 degrees


# %% archive helpers
IDX = """595:100:d=2024011500:PRATE:surface:24-30 hour ave fcst:
596:200:d=2024011500:APCP:surface:24-30 hour acc fcst:
597:300:d=2024011500:APCP:surface:0-30 hour acc fcst:
598:350:d=2024011500:ACPCP:surface:24-30 hour acc fcst:
624:600:d=2024011500:CAPE:surface:30 hour fcst:
625:700:d=2024011500:CIN:surface:30 hour fcst:
636:900:d=2024011500:TCDC:entire atmosphere:30 hour fcst:
637:1000:d=2024011500:TCDC:entire atmosphere:24-30 hour ave fcst:
638:1100:d=2024011500:HGT:cloud ceiling:30 hour fcst:
"""


class TestArchive(unittest.TestCase):
    def test_idx_ranges(self):
        rr = gfs.ranges(gfs.parse_idx(IDX), 30, ["APCP", "TCDC", "CAPE"])
        self.assertEqual([(a, b) for a, b, _ in rr], [(200, 299), (600, 699), (1000, 1099)])
        with self.assertRaises(KeyError):
            gfs.ranges(gfs.parse_idx(IDX), 33, ["APCP"])

    def test_no_lookahead(self):
        t0 = datetime(2024, 1, 3, 9, 0, tzinfo=timezone.utc)
        for lead in (24, 72):
            c = gfs.cycle_before(t0, lead)
            self.assertEqual(c.hour % 6, 0)
            self.assertLessEqual(c + timedelta(hours=gfs.PUBLIC_DELAY_H), t0 - timedelta(hours=lead))
            self.assertGreater(c + timedelta(hours=6 + gfs.PUBLIC_DELAY_H), t0 - timedelta(hours=lead))

    def test_fh_covers_days(self):
        c = datetime(2024, 1, 1, 12, tzinfo=timezone.utc)
        dates = ["2024-01-03", "2024-01-04"]
        fh = gfs.fh_needed(c, "Australia/Sydney", dates)
        a = (datetime(2024, 1, 2, 13, tzinfo=timezone.utc) - c).total_seconds() / H     # local midnight, UTC+11
        b = (datetime(2024, 1, 4, 13, tzinfo=timezone.utc) - c).total_seconds() / H
        self.assertLessEqual(fh[0] - 3, a)
        self.assertGreaterEqual(fh[-1], b)
        self.assertTrue(all(f % 3 == 0 for f in fh))
        self.assertTrue(fh[0] % 6 == 3 or fh[0] == 3)     # a 6-hour bucket always has its 3-hour half

    def test_deaccumulate(self):
        # true 3-hour rain 24-27: 1.0, 27-30: 2.5, 30-33: 0.0, 33-36: 0.5; buckets reset every 6 hours
        b = pd.DataFrame({"s": [24, 24, 30, 30], "e": [27, 30, 33, 36], "value": [1.0, 3.5, 0.0, 0.5 - 1e-3]})
        b.loc[2, "value"] = 0.03
        b.loc[3, "value"] = 0.0     # rounding: the 6-hour bucket below its first half -> clipped to zero
        t0, t1, mm = gfs.deaccumulate(b)
        np.testing.assert_allclose(t0, [24, 27, 30, 33])
        np.testing.assert_allclose(mm, [1.0, 2.5, 0.03, 0.0])
        # a 6-hour bucket without its first half is dropped rather than guessed
        t0, _, mm = gfs.deaccumulate(b.iloc[[1, 2, 3]])
        np.testing.assert_allclose(t0, [30, 33])


# %% reduction
def hourly(day0_utc, hours, mm):
    t = day0_utc.timestamp() + np.arange(hours) * H
    return t, t + H, np.asarray(mm, float)


class TestReduce(unittest.TestCase):
    def test_play_window_and_wet_hours(self):
        tz = "Africa/Johannesburg"      # UTC+2, no daylight saving
        start = datetime(2026, 12, 16, 22, tzinfo=timezone.utc)      # local midnight on the 17th
        mm = np.zeros(48)
        mm[7 + 2] = 0.5                 # 09:00-10:00 local on the 17th (UTC 07)
        mm[7 + 5] = 0.1                 # 12:00-13:00, below the wet-hour threshold
        mm[22 + 1] = 4.0                # 23:00 local: in the day, outside the window
        mm[24 + 12] = 1.0
        cloud = (start.timestamp() + np.arange(0, 48, 6) * H, start.timestamp() + np.arange(6, 54, 6) * H,
                 np.linspace(0, 0.7, 8))
        d = red.day_rows("x", tz, ["2026-12-17", "2026-12-18"], rain=hourly(start, 40, mm[:40]), cloud=cloud,
                         issued_utc=start.timestamp() - 2 * 86400)
        self.assertEqual(list(d.columns[:len(DAY_COLS)]), list(DAY_COLS))
        r = d.iloc[0]
        self.assertAlmostEqual(r["rain_24h_mm"], 4.6)
        self.assertAlmostEqual(r["rain_play_mm"], 0.6)
        self.assertEqual(r["wet_hours_play"], 1)
        pa = play_window_utc("2026-12-17", tz)[0].timestamp()
        self.assertAlmostEqual(r["lead_days"], (pa - (start.timestamp() - 2 * 86400)) / 86400, places=3)
        # window 07-17 UTC; 6-hour blocks from 22 UTC: 07-10 at 0.1, 10-16 at 0.2, 16-17 at 0.3
        self.assertAlmostEqual(r["cloud_play"], (3 * 0.1 + 6 * 0.2 + 1 * 0.3) / 10)
        self.assertTrue(np.isnan(d.iloc[1]["rain_24h_mm"]))   # the 18th is not fully covered

    def test_three_hour_buckets_half_hour_zone(self):
        tz = "Asia/Kolkata"             # UTC+5:30: window 03:30-13:30 UTC
        t0 = datetime(2024, 1, 24, 18, tzinfo=timezone.utc).timestamp() + np.arange(0, 33, 3) * H
        mm = np.full(len(t0), 0.9)      # 0.3 mm an hour, every hour wet
        d = red.day_rows("x", tz, ["2024-01-25"], rain=(t0, t0 + 3 * H, mm))
        self.assertAlmostEqual(d.iloc[0]["rain_play_mm"], 3.0)
        self.assertAlmostEqual(d.iloc[0]["rain_24h_mm"], 7.2)
        self.assertEqual(d.iloc[0]["wet_hours_play"], 10)


# %% live
def om_response(start, hours, suffix=""):
    t = [int(start.timestamp() + k * H) for k in range(hours)]
    pr = [0.0] * hours
    pr[10] = 1.5
    pr[11] = None
    return {"latitude": -26.125, "longitude": 28.0, "generationtime_ms": 1.2, "utc_offset_seconds": 0,
            "timezone": "GMT", "timezone_abbreviation": "GMT", "elevation": 1750.0,
            "hourly_units": {"time": "unixtime", "precipitation": "mm", "precipitation_probability": "%",
                             "cloud_cover": "%", "cape": "J/kg"},
            "hourly": {"time": t, "precipitation" + suffix: pr,
                       "precipitation_probability" + suffix: [20] * hours,
                       "cloud_cover" + suffix: [50] * hours}}


class TestLive(unittest.TestCase):
    def test_parse_open_meteo(self):
        start = datetime(2026, 12, 15, 0, tzinfo=timezone.utc)
        for suffix in ("", "_gfs_seamless"):
            js = om_response(start, 24 * 9, suffix)
            d = live.parse_open_meteo(js, "the wanderers stadium", "Africa/Johannesburg",
                                      ["2026-12-17", "2026-12-18"], start.timestamp())
            self.assertEqual(len(d), 2)
            self.assertTrue((d["kind"] == "forecast").all())
            self.assertAlmostEqual(d["cloud_play"].iloc[0], 0.5)
            self.assertAlmostEqual(d["pop_play"].iloc[0], 0.2)
            self.assertTrue(np.isnan(d["cape_max_play"].iloc[0]))     # field absent -> NaN, no error
        # hour 10 UTC on the 15th is 12:00 local: not one of the fixture days
        self.assertAlmostEqual(d["rain_24h_mm"].sum(), 0.0)

    def test_parse_bad_inputs(self):
        for js in (None, [], {}, {"error": True, "reason": "x"}, {"hourly": {"time": []}},
                   {"hourly": {"time": [1, 2], "precipitation": [0.1]}}):
            d = live.parse_open_meteo(js, "v", "UTC", ["2026-12-17"], 0.0)
            self.assertTrue(d.empty)

    def test_forecast_days_never_raises(self):
        now = datetime(2026, 12, 12, tzinfo=timezone.utc)
        self.assertTrue(live.forecast_days("no such ground", "2026-12-17", now=now).empty)
        self.assertTrue(live.forecast_days("adelaide oval", "2027-03-17", now=now).empty)     # beyond horizon
        self.assertTrue(live.forecast_days("adelaide oval", "not a date", now=now).empty)
        boom = mock.Mock(side_effect=OSError("network down"))
        with mock.patch("urllib.request.urlopen", boom):
            d = live.forecast_days("adelaide oval", "2026-12-17", now=now)
        self.assertTrue(d.empty)
        self.assertEqual(list(d.columns), list(DAY_COLS))

    def test_forecast_days_open_meteo(self):
        now = datetime(2026, 12, 12, tzinfo=timezone.utc)
        js = om_response(datetime(2026, 12, 15, tzinfo=timezone.utc), 24 * 9)
        with mock.patch.object(live, "from_gfs_aws", side_effect=OSError("no")), \
                mock.patch.object(live.urllib.request, "urlopen") as u:
            import json
            u.return_value.__enter__.return_value.read.return_value = json.dumps(js).encode()
            d = live.forecast_days("the wanderers stadium", "2026-12-17", now=now)
        self.assertEqual(len(d), 5)
        self.assertEqual(d["source"].iloc[0], "open-meteo-gfs")
        self.assertEqual(list(d.columns[:len(DAY_COLS)]), list(DAY_COLS))


if __name__ == "__main__":
    unittest.main()
