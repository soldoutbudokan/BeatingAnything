# Ontario edge watcher: scope (December 14, 2026)

Goal: a cheap always-on script that checks Ontario books for any positive-EV price or boost and pushes a phone alert, so an agent only handles what code can't price.

## Sources

| Source | Role | Status |
|---|---|---|
| Pinnacle guest API | Fair-price reference | Working. `beating/power.py` reads it from GitHub's runners (last run December 14, 04:35 UTC, all three leagues priced). Public key is in the web client. |
| FanDuel sbapi | Devig source (Tirth's rule) | Working. The PointsBet monitor read FanDuel NJ from the cloud and FanDuel ON from a Canadian home connection with `curl_cffi`. NJ prices matched ON on 99.3% of rungs (September 30 check). |
| PROLINE+ (Kambi offering API) | Target book: straight prices and boosts | **Not verified.** OLG moved PROLINE+ to Kambi in January 2026. Kambi's public JSON shape is known from other operators, but OLG's operator code is not. PROLINE+'s site refused the cloud browser all day on December 14. |
| BetMGM Ontario (Entain CDS API) | Target book: Lion's Boosts | **Not built.** The CDS `bettingoffer` API is public on US BetMGM sites with a site access id; the Ontario access id and boost feed are unconfirmed. |
| FanDuel, PointsBet, theScore boosts | — | Out of scope: boosts need a login. |

These were not re-tested from the cloud on December 14: this session's network blocks sportsbook hosts. `tools/probe_edge_sources.py` does the check in about 20 requests from a home connection, and prints the Kambi host and operator code to set.

## Design

- **Where it runs:** Tirth's Mac, as a launchd job (`config/com.beatinganything.edge-watch.plist`), the same way the PointsBet monitor is set up. Ontario hosts refuse cloud addresses, so a home connection is required for FanDuel ON, PROLINE+ and BetMGM ON. A small always-on box at home (Raspberry Pi or mini PC) does the same if the Mac sleeps.
- **Not GitHub Actions:** free for this public repo, but it can only reach Pinnacle and FanDuel NJ from US addresses, and its scheduler drops most slots (the hourly power-rankings job ran 3 times on December 13 despite a 10-minute cron).
- **How often:** every 5 minutes. One cycle is about 1 Pinnacle call per league, 1 FanDuel page plus 1 call per game, and the same for Kambi: roughly 30 to 60 requests a cycle at NHL/NBA/NFL volume, with pauses.
- **Fair price:** worst case of multiplicative, additive, power and Shin, per reference book, then the lower of FanDuel and Pinnacle (`--rule min`; `fanduel` or `pinnacle` to use one).
- **Alerts:** phone pings only, no website. [ntfy](https://ntfy.sh) pushes to a private topic (free app on iOS and Android) for any edge of 5% or more (`--min-ev` or `EDGE_MIN_EV` to change it). Each ping gives the book, selection, game and start time (Toronto), offered vs fair odds, the edge, and the devig method and reference book that set the fair price. Each edge pings once a day unless it rises by a point.
- **Agent hand-off:** boosts whose legs share a game, and Kambi-tagged boosts not yet mapped to markets, go to `data/live/edge-watch/needs_agent.jsonl`. Everything else is priced by code.
- **Boosts the code can't read:** list them in `config/edge-watch-boosts.json` (example in `edge-watch-boosts.example.json`).

## Cost

| Piece | Monthly |
|---|---|
| Run on the Mac | $0 (it must stay awake) |
| Raspberry Pi or mini PC at home | about $80 to $150 once, about $1 of power |
| ntfy alerts | $0 |
| Agent pricing of same-game boosts | only when the queue has items |

## Risks

- **Terms:** the books' terms prohibit automated access. Expect blocks or IP bans. Keep request rates low and never automate betting.
- **Account limits:** a steady run of +EV bets, especially boosts and stale lines, tends to get accounts limited or boost-restricted.
- **Stale prices:** a gap can be a feed delay that closes before a bet is placed. Check the price in the app before betting.
- **Unverified parsers:** the Kambi parser follows the shape used by other Kambi books; the first home run will show whether OLG's labels match.

## Next steps

1. Run `python tools/probe_edge_sources.py` from home (with `pip install curl_cffi`) and paste the output.
2. Set `KAMBI_HOST` and `KAMBI_OPERATOR`, then `python -m tools.edge_watch --once --dry`.
3. Build the BetMGM Ontario parser once the probe shows its access id and fixture call.
4. Install the launchd job with a private `NTFY_TOPIC`.
