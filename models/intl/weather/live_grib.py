"""The current GFS run at a ground, read from NOAA's AWS bucket with numpy alone (no GRIB library).

GFS one-degree fields use GRIB2 data representation template 5.3 (complex packing with spatial differencing).
`unpack` decodes 5.0, 5.2 and 5.3 on a regular lat-lon grid (template 3.0) as the WMO tables define them; it is
tested field by field against eccodes on the archived files (tests/test_intl_weather_forecast.py and
`python -m models.intl.weather.live_grib check`). Fetching, de-accumulation and the reduction to days are the
archive's own (gfs.py, gfs_reduce.py), so a live row and an archived row are the same kind of number.
"""
# %% imports
import struct
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from models.intl.weather import gfs, gfs_reduce as red

TIMEOUT = 8.0
THREADS = 8
_CACHE = {}          # (cycle, fh) -> list of (var, start, end, grid dict, values); kept for the life of the process


# %% grib2
def _sm(b):
    """Sign-magnitude integer from bytes (GRIB2 signed fields)."""
    v = int.from_bytes(b, "big")
    top = 1 << (8 * len(b) - 1)
    return -(v & (top - 1)) if v & top else v


def _bits(buf, off, width):
    """Unsigned integers of the given bit widths starting at the given bit offsets (vectorised, width <= 56)."""
    off = np.asarray(off, np.int64)
    width = np.asarray(width, np.int64)
    pad = np.concatenate([np.frombuffer(buf, np.uint8), np.zeros(8, np.uint8)])
    byte = off >> 3
    word = np.zeros(len(off), np.uint64)
    for k in range(8):
        word = (word << np.uint64(8)) | pad[byte + k].astype(np.uint64)
    shift = (64 - (off & 7) - width).astype(np.uint64)
    mask = (np.uint64(1) << width.astype(np.uint64)) - np.uint64(1)
    return ((word >> shift) & mask).astype(np.int64)


def sections(msg):
    """{section number: bytes} of one GRIB2 message."""
    if msg[:4] != b"GRIB" or msg[7] != 2:
        raise ValueError("not GRIB2")
    total = int.from_bytes(msg[8:16], "big")
    i, out = 16, {}
    while i < total - 4:
        n = int.from_bytes(msg[i:i + 4], "big")
        out[msg[i + 4]] = msg[i:i + n]
        i += n
    if msg[total - 4:total] != b"7777":
        raise ValueError("no end marker")
    return out, total


def grid(s3):
    """Template 3.0 (regular lat-lon): Ni, Nj, first point, increments, scanning mode."""
    if int.from_bytes(s3[12:14], "big") != 0:
        raise ValueError("grid template not 3.0")
    ni, nj = int.from_bytes(s3[30:34], "big"), int.from_bytes(s3[34:38], "big")
    la1, lo1 = _sm(s3[46:50]) * 1e-6, _sm(s3[50:54]) * 1e-6
    di, dj = int.from_bytes(s3[63:67], "big") * 1e-6, int.from_bytes(s3[67:71], "big") * 1e-6
    scan = s3[71]
    if scan & 0b11100000 not in (0, 0b01000000):
        raise ValueError("unsupported scanning mode")
    return {"Ni": ni, "Nj": nj, "lat0": la1, "lon0": lo1, "dlat": dj if scan & 0b01000000 else -dj, "dlon": di}


def unpack(msg):
    """(grid dict, values as float64 array in scan order) of one GRIB2 message."""
    s, total = sections(msg)
    g = grid(s[3])
    s5, s7 = s[5], s[7]
    n = int.from_bytes(s5[5:9], "big")
    tmpl = int.from_bytes(s5[9:11], "big")
    ref = struct.unpack(">f", s5[11:15])[0]
    e, d, nb = _sm(s5[15:17]), _sm(s5[17:19]), s5[19]
    data = s7[5:]
    if tmpl == 0:
        x = _bits(data, np.arange(n) * nb, np.full(n, nb)) if nb else np.zeros(n, np.int64)
    elif tmpl in (2, 3):
        if s5[22] != 0:
            raise ValueError("missing-value management not supported")
        ng = int.from_bytes(s5[31:35], "big")
        wref, wbits = s5[35], s5[36]
        lref, linc = int.from_bytes(s5[37:41], "big"), s5[41]
        llast, lbits = int.from_bytes(s5[42:46], "big"), s5[46]
        pos = 0
        if tmpl == 3:
            order, nby = s5[47], s5[48]
            iv = [_sm(data[k * nby:(k + 1) * nby]) for k in range(order + 1)]
            pos = (order + 1) * nby * 8
        gref = _bits(data, pos + np.arange(ng) * nb, np.full(ng, nb)) if nb else np.zeros(ng, np.int64)
        pos += -(-ng * nb // 8) * 8
        gw = wref + (_bits(data, pos + np.arange(ng) * wbits, np.full(ng, wbits)) if wbits else 0)
        pos += -(-ng * wbits // 8) * 8
        gl = lref + linc * (_bits(data, pos + np.arange(ng) * lbits, np.full(ng, lbits)) if lbits else 0)
        gl = np.asarray(gl, np.int64).copy() if np.ndim(gl) else np.full(ng, gl, np.int64)
        gl[-1] = llast
        pos += -(-ng * lbits // 8) * 8
        gw = np.broadcast_to(np.asarray(gw, np.int64), (ng,))
        if gl.sum() != n:
            raise ValueError("group lengths do not add up")
        w = np.repeat(gw, gl)
        starts = pos + np.concatenate([[0], np.cumsum(gl * gw)[:-1]])
        off = np.repeat(starts, gl) + (np.arange(n) - np.repeat(np.cumsum(gl) - gl, gl)) * w
        x = np.repeat(gref, gl) + np.where(w > 0, _bits(data, off, np.maximum(w, 1)), 0)
        if tmpl == 3:
            order, mn = s5[47], iv[-1]
            if order == 1:
                a = x.copy()
                a[0] = iv[0]
                a[1:] += mn
                x = np.cumsum(a)
            elif order == 2:
                a = x + mn
                g1 = iv[1] - iv[0]
                diffs = np.concatenate([[g1], g1 + np.cumsum(a[2:])])
                x = np.concatenate([[iv[0]], iv[0] + np.cumsum(diffs)])
            else:
                raise ValueError("spatial differencing order")
    else:
        raise ValueError(f"data template 5.{tmpl} not supported")
    vals = (ref + x.astype(np.float64) * 2.0 ** e) / 10.0 ** d
    if s.get(6, b"\xff" * 6)[5] == 0:     # bitmap: values only where the bit is set
        bm = np.unpackbits(np.frombuffer(s[6][6:], np.uint8))[:g["Ni"] * g["Nj"]].astype(bool)
        full = np.full(g["Ni"] * g["Nj"], np.nan)
        full[bm] = vals
        vals = full
    if len(vals) != g["Ni"] * g["Nj"]:
        raise ValueError("value count does not match the grid")
    return g, vals


def messages(blob):
    """Split concatenated GRIB2 messages."""
    out, i = [], 0
    while i + 16 <= len(blob) and blob[i:i + 4] == b"GRIB":
        n = int.from_bytes(blob[i + 8:i + 16], "big")
        out.append(blob[i:i + n])
        i += n
    return out


def at_points(g, vals, lat, lon):
    idx, w = gfs.bilinear_weights(np.asarray(lat, float), np.asarray(lon, float), g["lat0"], g["lon0"],
                                  g["dlat"], g["dlon"], g["Ni"], g["Nj"])
    return np.sum(vals[idx] * w, 1)


# %% fetch the current run
def _get(url, rng=None, timeout=TIMEOUT):
    return gfs.http(url, rng=rng, timeout=timeout, tries=2)


def fetch_fields(cycle, fh, deadline):
    """[(var, start, end, grid, values)] for the wanted fields of one file of the current run, or None."""
    k = (cycle, fh)
    if k in _CACHE:
        return _CACHE[k]
    if time.time() > deadline:
        return None
    url = f"{gfs.BUCKET}/{gfs.key(cycle, fh)}"
    tail = _get(url + ".idx", rng="-16000")
    if tail is None:
        return None
    try:
        rr = gfs.ranges(gfs.parse_idx(tail.decode("ascii", "replace")), fh, gfs.wanted(fh))
    except KeyError:
        full = _get(url + ".idx")
        if full is None:
            return None
        rr = gfs.ranges(gfs.parse_idx(full.decode("ascii", "replace")), fh, gfs.wanted(fh))
    out = []
    for a, b, ln in rr:
        body = _get(url, rng=f"{a}-{b}")
        if body is None or len(body) != b - a + 1:
            return None
        g, v = unpack(body)
        var = ln.split(":")[3]
        step = ln.split(":")[5]
        if var == "CAPE":
            s = e = fh
        else:
            s, e = (int(x) for x in step.split(" ")[0].split("-"))
        out.append((var, s, e, g, v))
    _CACHE[k] = out
    return out


def current_cycle(max_fh, now=None, deadline=None):
    """Latest cycle whose file at max_fh has an index on AWS."""
    now = now or datetime.now(timezone.utc)
    c = now.replace(hour=now.hour - now.hour % 6, minute=0, second=0, microsecond=0)
    for _ in range(6):
        if deadline and time.time() > deadline:
            return None
        if _get(f"{gfs.BUCKET}/{gfs.key(c, max_fh)}.idx", rng="0-100") is not None:
            return c
        c -= timedelta(hours=6)
    return None


def forecast(venue, lat, lon, tz, dates, deadline=None, now=None):
    """Per-day rows from the latest public GFS run; empty frame when it cannot."""
    deadline = deadline or time.time() + 60
    now = now or datetime.now(timezone.utc)
    c0 = now.replace(hour=now.hour - now.hour % 6, minute=0, second=0, microsecond=0)
    fh_max = min(max(gfs.fh_needed(c0, tz, dates)), 384)
    c = current_cycle(min(fh_max + 12, 384), now, deadline)
    if c is None:
        return red.empty()
    fhs = [f for f in gfs.fh_needed(c, tz, dates) if 0 < f <= 384]
    with ThreadPoolExecutor(THREADS) as ex:
        got = list(ex.map(lambda f: fetch_fields(c, f, deadline), fhs))
    rows = [(var, s, e, 0, float(at_points(g, v, [lat], [lon])[0]))
            for fl in got if fl for var, s, e, g, v in fl]
    if not rows:
        return red.empty()
    pts = pd.DataFrame(rows, columns=["var", "s", "e", "pt", "value"])
    rain, cloud, cape = gfs.series(pts, c)
    issued = min(c + timedelta(hours=gfs.PUBLIC_DELAY_H), now)
    d = red.day_rows(venue, tz, dates, rain=rain, cloud=cloud, cape=cape, issued_utc=issued.timestamp(), source="gfs")
    return d[d[["rain_24h_mm", "cloud_play"]].notna().any(axis=1)]


# %% check against eccodes
def check(n=200, seed=0):
    """Decode archived messages with both decoders; report the largest difference."""
    import eccodes as ec
    files = sorted((gfs.GFS_RAW / gfs.RES).rglob("*.grb2"))
    rng = np.random.default_rng(seed)
    worst, k = 0.0, 0
    for p in rng.choice(files, min(n, len(files)), replace=False):
        blob = p.read_bytes()
        for m in messages(blob):
            h = ec.codes_new_from_message(m)
            ref = ec.codes_get_values(h)
            ec.codes_release(h)
            _, v = unpack(m)
            worst = max(worst, float(np.max(np.abs(v - ref))))
            k += 1
    return k, worst


if __name__ == "__main__":
    if sys.argv[1:2] == ["check"]:
        print("messages, largest abs difference:", check(int(sys.argv[2]) if len(sys.argv) > 2 else 200))
