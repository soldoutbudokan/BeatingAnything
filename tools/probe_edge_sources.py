#!/usr/bin/env python3
"""Run once from home: which signed-out odds sources answer from this connection, and what they return.

  pinnacle      guest API (fair-price reference)
  fanduel_on    FanDuel Ontario sbapi (the devig source in Tirth's rules)
  proline       PROLINE+ (OLG, on Kambi since January 2026): reads proline.ca for the Kambi host and operator code,
                then reads one NHL board and looks for anything tagged as a boost
  betmgm_on     BetMGM Ontario: looks for the site's public access id, then reads the CDS betting-offer API

About 20 GET requests, 0.6 s apart. Never logs in, opts in, or touches a betslip. Paste the printed JSON back to
Claude; for PROLINE+, set KAMBI_HOST and KAMBI_OPERATOR for tools/edge_watch.py from what it finds.

python tools/probe_edge_sources.py
"""
# %% imports and settings
import gzip
import json
import re
import time
import urllib.error
import urllib.request

try:  # Ontario hosts expect a browser TLS profile
    from curl_cffi import requests as cffi
except ImportError:
    cffi = None

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/128.0 Safari/537.36"
PAUSE = 0.6
PIN = "https://guest.api.arcadia.pinnacle.com/0.1"
PIN_KEY = "CmX2KcMrXuFmNg6YFbmTxE0y9CIrOi0R"  # public key embedded in Pinnacle's web client
FD_AK = "FhMFpcPWXMeyZxOx"  # public key embedded in FanDuel's web client
FD_ON = ("https://sbapi.on.sportsbook.fanduel.ca/api", "https://sportsbook.fanduel.ca")
KAMBI_HOSTS = ["eu-offering-api.kambicdn.com", "us1-offering-api.kambicdn.com"]
KAMBI_OPS = ["olgca", "olg", "prolineplus"]  # fallbacks if proline.ca's own page doesn't name one
KAMBI_QS = "lang=en_CA&market=CA&client_id=2&channel_id=1"
MGM = "https://sports.on.betmgm.ca"
results = {}


# %% http
def get(url, headers=None, text=False):
    """(status, body); status None means the connection failed. body is parsed JSON unless text=True."""
    h = {"User-Agent": UA, "Accept": "text/html" if text else "application/json", **(headers or {})}
    time.sleep(PAUSE)
    try:
        if cffi:
            r = cffi.get(url, headers=h, impersonate="chrome", timeout=20)
            if r.status_code != 200:
                return r.status_code, None
            return 200, (r.text if text else r.json())
        h["Accept-Encoding"] = "gzip"
        with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=20) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
            body = raw.decode("utf-8", "replace")
            return r.status, (body if text else json.loads(body))
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {str(e)[:120]}"


def report(source, ok, summary):
    results[source] = dict(ok=ok, summary=summary)
    print(f"{source:11s} {'OK' if ok else 'NO'}  {summary}")


def boost_hits(obj, path="", out=None):
    """Where a key or text mentions a boost."""
    out = [] if out is None else out
    if isinstance(obj, dict):
        for k, v in obj.items():
            if "boost" in str(k).lower() and v not in (None, False, [], {}):
                out.append(f"{path}.{k}")
            boost_hits(v, f"{path}.{k}", out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:400]):
            boost_hits(v, f"{path}[{i}]", out)
    elif isinstance(obj, str) and "boost" in obj.lower():
        out.append(f"{path}={obj[:60]}")
    return out


# %% pinnacle
def probe_pinnacle():
    h = {"X-API-Key": PIN_KEY}
    s1, mu = get(f"{PIN}/leagues/1456/matchups", h)
    s2, mk = get(f"{PIN}/leagues/1456/markets/straight", h)
    if not (isinstance(mu, list) and isinstance(mk, list)):
        return report("pinnacle", False, f"NHL matchups {s1}, markets {s2}")
    games = [m for m in mu if m.get("type") == "matchup" and not m.get("parentId")]
    props = [m for m in mu if (m.get("special") or {}).get("category") == "Player Props"]
    report("pinnacle", True, f"NHL {len(games)} games, {len(props)} player props, {len(mk)} markets")


# %% fanduel ontario
def probe_fanduel():
    api, site = FD_ON
    h = {"Origin": site, "Referer": site + "/"}
    s, page = get(f"{api}/content-managed-page?page=CUSTOM&customPageId=nhl&pbHorizontal=false&_ak={FD_AK}&timezone=America%2FToronto", h)
    if not isinstance(page, dict):
        return report("fanduel_on", False, f"NHL page {s} {page if isinstance(page, str) else ''}")
    att = page.get("attachments") or {}
    report("fanduel_on", True, f"NHL {len(att.get('events') or {})} events, {len(att.get('markets') or {})} markets; boost mentions {boost_hits(page)[:3]}")


# %% proline+ (kambi)
def probe_proline():
    notes, found = [], None
    s, html = get("https://www.proline.ca/", text=True)
    notes.append(f"proline.ca {s}")
    if isinstance(html, str) and s == 200:
        ops = sorted(set(re.findall(r"offering/v2018/([a-z0-9]+)", html)))
        hosts = sorted(set(re.findall(r"([a-z0-9.-]*offering[a-z0-9.-]*kambi[a-z0-9.-]*\.(?:com|org|net))", html)))
        notes.append(f"page names operators {ops[:4]} hosts {hosts[:4]}")
        KAMBI_OPS[:0] = [o for o in ops if o not in KAMBI_OPS]
        KAMBI_HOSTS[:0] = [x for x in hosts if x not in KAMBI_HOSTS]
    for host in KAMBI_HOSTS:
        for op in KAMBI_OPS:
            st, g = get(f"https://{host}/offering/v2018/{op}/group.json?{KAMBI_QS}")
            if st == 200 and isinstance(g, dict):
                found = (host, op)
                break
        if found:
            break
    if not found:
        return report("proline", False, "; ".join(notes) + "; no Kambi operator answered")
    host, op = found
    base = f"https://{host}/offering/v2018/{op}"
    s, lv = get(f"{base}/listView/ice_hockey/nhl/all/all/matches.json?{KAMBI_QS}&useCombined=true")
    events = (lv or {}).get("events", []) if isinstance(lv, dict) else []
    detail = f"NHL list {s}, {len(events)} events"
    hits = boost_hits(lv) if isinstance(lv, dict) else []
    if events:
        s2, bo = get(f"{base}/betoffer/event/{events[0]['event']['id']}.json?{KAMBI_QS}&includeParticipants=true")
        offers = bo.get("betOffers", []) if isinstance(bo, dict) else []
        labels = sorted({(o.get("criterion") or {}).get("label", "") for o in offers})
        tags = sorted({t for o in offers for t in o.get("tags", [])})
        hits += boost_hits(bo) if isinstance(bo, dict) else []
        detail += f"; one game: {len(offers)} offers, tags {tags[:10]}, labels {labels[:8]}"
    report("proline", True, "; ".join(notes) + f"; KAMBI_HOST={host} KAMBI_OPERATOR={op}; {detail}; boost mentions {hits[:5]}")


# %% betmgm ontario
def probe_betmgm():
    notes, access = [], None
    for path in ("/en/api/clientconfig", "/en/sports"):
        s, body = get(MGM + path, text=True)
        notes.append(f"{path} {s}")
        if isinstance(body, str) and s == 200:
            m = re.search(r'"?accessId"?\s*[:=]\s*"([A-Za-z0-9=]{20,})"', body) or re.search(r"x-bwin-accessid=([A-Za-z0-9=]{20,})", body)
            if m:
                access = m.group(1)
                break
    if not access:
        return report("betmgm_on", False, "; ".join(notes) + "; no access id on the site's pages")
    qs = ("lang=en-ca&country=CA&userCountry=CA&subdivision=CA-Ontario&fixtureTypes=Standard&state=Latest"
          "&offerMapping=Filtered&offerCategories=Gridable&sportIds=12&skip=0&take=20&sortBy=Tags")
    s, fx = get(f"{MGM}/cds-api/bettingoffer/fixtures?x-bwin-accessid={access}&{qs}", {"Referer": MGM + "/"})
    if not isinstance(fx, dict):
        return report("betmgm_on", False, "; ".join(notes) + f"; access id found; CDS fixtures {s}")
    report("betmgm_on", True, "; ".join(notes) + f"; CDS fixtures: {len(fx.get('fixtures', []))} hockey; boost mentions {boost_hits(fx)[:5]}")


# %% run
if __name__ == "__main__":
    print(f"curl_cffi {'installed' if cffi else 'missing (Ontario hosts may refuse plain clients)'}")
    for name, fn in [("pinnacle", probe_pinnacle), ("fanduel_on", probe_fanduel), ("proline", probe_proline), ("betmgm_on", probe_betmgm)]:
        try:
            fn()
        except Exception as e:  # noqa: BLE001  one source failing must not hide the others
            report(name, False, f"probe error {type(e).__name__}: {str(e)[:200]}")
    print(json.dumps(results, indent=1))
