"""Weather stations for each Test ground: the best nearby NOAA stations by distance, height and coverage.

Two networks. ISD (hourly airport and synoptic reports, NOAA global-hourly on AWS) gives rain inside the playing
hours; its public copy ends in August 2025. GHCN-Daily (NOAA, AWS) gives daily rain totals and runs to the present
for many stations. Up to three ISD and two GHCN stations are kept per ground so gaps can be filled.

Score (lower is better): distance in km + |height gap| / 50 m + 40 x (1 - coverage), where coverage is the share
of 2001-2025 (ISD) or 2001-2026 (GHCN, PRCP years) with data. The ground's height is not in the grounds table; the
nearest station's height stands in for it (grounds are in or next to the city the stations serve).

    python -m models.intl.weather.stations list   # bucket listings 2001-2025 -> data/raw/weather/isd/listing_hourly/
    python -m models.intl.weather.stations        # needs the ISD history, GHCN station and inventory files and the
                                                  # listings under data/raw/weather/; writes stations.csv
"""
# %% imports
import numpy as np
import pandas as pd

from models.intl.weather.schema import RAW, STATIC, grounds

STATIONS = STATIC / "stations.csv"
MAX_KM = {"isd": 75.0, "ghcn": 40.0}
KEEP = {"isd": 3, "ghcn": 2}
Y0, Y1 = 2001, {"isd": 2025, "ghcn": 2026}


# %% listings
def list_hourly(out=RAW / "isd" / "listing_hourly", bucket="noaa-global-hourly-pds"):
    """Every key and size per year in the global-hourly bucket (raw XML pages kept), one tsv per year."""
    import re
    import time
    import urllib.parse
    import urllib.request
    out.mkdir(parents=True, exist_ok=True)
    for y in range(Y0, Y1["isd"] + 1):
        f = out / f"{y}.tsv"
        if f.exists():
            continue
        rows, tok, k = [], None, 0
        while True:
            q = {"list-type": "2", "prefix": f"{y}/"} | ({"continuation-token": tok} if tok else {})
            req = urllib.request.Request(f"https://{bucket}.s3.amazonaws.com/?" + urllib.parse.urlencode(q),
                                         headers={"User-Agent": "research-client"})
            body = urllib.request.urlopen(req, timeout=60).read().decode()
            (out / f"{y}.page{k}.xml").write_text(body)
            k += 1
            rows += re.findall(r"<Key>([^<]*)</Key>.*?<Size>(\d+)</Size>", body)
            m = re.search(r"<NextContinuationToken>([^<]*)</NextContinuationToken>", body)
            time.sleep(0.3)
            if not m:
                break
            tok = m.group(1)
        f.write_text("\n".join(f"{a}\t{b}" for a, b in rows))


# %% helpers
def km(lat1, lon1, lat2, lon2):
    """Great-circle distance in km (vectorised over the second point)."""
    p1, p2 = np.radians(lat1), np.radians(lat2)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * np.arcsin(np.sqrt(np.clip(a, 0, 1)))


FULL_YEAR_BYTES = 800_000      # a global-hourly station-year this size or more counts as a full year (3-hourly synops)


def isd_listing(raw=RAW / "isd" / "listing_hourly"):
    """Bytes per station and year from the saved bucket listings (isd-inventory.csv is complete only from 2020)."""
    rows = []
    for y in range(Y0, Y1["isd"] + 1):
        p = raw / f"{y}.tsv"
        if p.exists():
            d = pd.read_csv(p, sep="\t", names=["key", "bytes"], dtype={"key": str})
            rows.append(d.assign(id=d["key"].str[5:16], year=y))
    return pd.concat(rows, ignore_index=True)[["id", "year", "bytes"]]


def isd_table(raw=RAW / "isd"):
    """ISD stations with position, height and coverage 2001-2025 (mean over years of min(1, bytes / FULL_YEAR_BYTES))."""
    h = pd.read_csv(raw / "isd-history.csv", dtype=str)
    h = h.rename(columns={"STATION NAME": "name", "ELEV(M)": "elev", "LAT": "lat", "LON": "lon"})
    h["id"] = h["USAF"] + h["WBAN"]
    for c in ("lat", "lon", "elev"):
        h[c] = pd.to_numeric(h[c], errors="coerce")
    h = h[h["lat"].notna() & h["lon"].notna() & ~((h["lat"] == 0) & (h["lon"] == 0)) & (h["END"] >= f"{Y0}0101")]
    ls = isd_listing(raw / "listing_hourly")
    ls["cov"] = (ls["bytes"] / FULL_YEAR_BYTES).clip(upper=1.0)
    cov = ls.groupby("id")["cov"].sum() / (Y1["isd"] - Y0 + 1)
    last = ls[ls["cov"] > 0.2].groupby("id")["year"].max()
    h = h.drop_duplicates("id")
    h["coverage"] = h["id"].map(cov).fillna(0.0)
    h["last_year"] = h["id"].map(last)
    return h[["id", "name", "lat", "lon", "elev", "coverage", "last_year"]].assign(network="isd")


def ghcn_table(raw=RAW / "ghcn"):
    """GHCN-Daily stations with PRCP, their position, height and the share of 2001-2026 inside their PRCP years."""
    st = pd.read_fwf(raw / "ghcnd-stations.txt", colspecs=[(0, 11), (12, 20), (21, 30), (31, 37), (41, 71)],
                     names=["id", "lat", "lon", "elev", "name"], dtype={"id": str})
    inv = pd.read_fwf(raw / "ghcnd-inventory.txt", colspecs=[(0, 11), (31, 35), (36, 40), (41, 45)],
                      names=["id", "el", "first", "last"], dtype={"id": str})
    inv = inv[inv["el"] == "PRCP"]
    span = (np.minimum(inv["last"], Y1["ghcn"]) - np.maximum(inv["first"], Y0) + 1).clip(lower=0)
    inv = inv.assign(coverage=span / (Y1["ghcn"] - Y0 + 1), last_year=inv["last"])[["id", "coverage", "last_year"]]
    st = st.merge(inv, on="id")
    st = st[st["coverage"] > 0]
    st["elev"] = st["elev"].where(st["elev"] > -999)
    return st[["id", "name", "lat", "lon", "elev", "coverage", "last_year"]].assign(network="ghcn")


# %% choose
def choose(g, cands, keep=KEEP, max_km=MAX_KM):
    """Rank candidate stations for each ground; returns one row per (ground, network, rank)."""
    rows = []
    allc = pd.concat(cands.values(), ignore_index=True)
    for r in g.itertuples(index=False):
        d_all = km(r.lat, r.lon, allc["lat"].to_numpy(), allc["lon"].to_numpy())
        near = allc.assign(km=d_all)
        near = near[near["elev"].notna()].sort_values("km")
        z0 = float(near["elev"].iloc[0]) if len(near) else np.nan
        for net, c in cands.items():
            d = km(r.lat, r.lon, c["lat"].to_numpy(), c["lon"].to_numpy())
            c = c.assign(km=d)[d <= max_km[net]].copy()
            c = c[c["coverage"] > 0.05]
            if not len(c):
                continue
            dz = (c["elev"] - z0).abs().fillna(200.0) if np.isfinite(z0) else 0.0
            c["dz"] = dz
            c["score"] = c["km"] + dz / 50.0 + 40.0 * (1 - c["coverage"])
            c = c.sort_values("score").head(keep[net])
            for k, s in enumerate(c.itertuples(index=False)):
                rows.append({"venue": r.venue, "country": r.country, "network": net, "rank": k + 1, "station": s.id,
                             "name": str(s.name).strip(), "lat": round(s.lat, 4), "lon": round(s.lon, 4),
                             "elev": s.elev, "km": round(s.km, 1), "dz": round(float(s.dz), 0) if np.isfinite(s.dz) else np.nan,
                             "coverage": round(s.coverage, 3), "last_year": s.last_year, "score": round(s.score, 2)})
    return pd.DataFrame(rows)


def build():
    g = grounds()
    t = choose(g, {"isd": isd_table(), "ghcn": ghcn_table()})
    t.to_csv(STATIONS, index=False)
    return t


def load():
    return pd.read_csv(STATIONS, dtype={"station": str})


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["list"]:
        list_hourly()
        sys.exit()
    t = build()
    pd.set_option("display.width", 220)
    print(t[t["rank"] == 1].pivot_table(index="venue", columns="network", values=["km", "coverage"]).round(2).to_string())
    print(t.groupby("network")[["km", "coverage"]].describe().round(2).to_string())
    miss = set(grounds()["venue"]) - set(t.loc[t["network"] == "isd", "venue"])
    print("grounds without an ISD station:", sorted(miss))
