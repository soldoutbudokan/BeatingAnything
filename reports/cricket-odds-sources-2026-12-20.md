# Cricket: where historical odds can be had

December 20, 2026. A search for match-result odds for Tests, ODIs and the IPL, what each source holds, what was
captured, and what was wrong with prices already in hand. Model results are in
[cricket-test-books-2026-12-20.md](cricket-test-books-2026-12-20.md).

> **Added 30 December.** Polymarket's trade records give back what its price history had lost, including the detail of IPL 2025, so
> "lost for good" below is wrong. No free source of Test odds from before 2025 turned up. See
> [the second search](#30-december-a-second-search) at the end.

## Summary

* **Before today** the repo priced 45 Tests at four sources (Kalshi, Polymarket, Pinnacle, Betfair), all from
  2025-26. IPL 2026 had three sources and IPL 2025 had Polymarket for 45 matches, but the raw captures were
  gitignored and went with the container. ODIs had nothing.
* **Captured today.** 21 more bookmakers for the 2026 Tests (805 price rows on 47 Tests, from 204 on 45). ODI
  prices for 82 matches from Kalshi (62) and Polymarket (76), September 2025 to December 2026. IPL 2026 again from
  Pinnacle and Betfair, now with a small tracked table.
* **Lost for good.** Polymarket's minute-level history of IPL 2025. Its history API now returns one 3-hour bucket
  every 12 hours for those markets.
* **Found, checked, not committed.** A third-party scrape of OddsPortal's IPL closing odds, 2010 to 2026. It
  agrees with Betfair and Pinnacle ten minutes before the start to a median 0.007 to 0.009. The repository that holds it has no
  licence, so only numbers derived from it are in this repo.
* **Errors in prices already in hand.** Market start times were wrong on one Test and several ODIs, and one ODI
  market had been keyed to the wrong match. A start table from ESPN now checks every market (below).
* **Not reachable from this environment.** OddsPortal itself, which has closing odds for Tests, ODIs and the IPL
  back to about 2009, and Betfair's own archive, which three hobby projects use for cricket from 2021. Each needs
  one thing from the owner (below). Nothing free reaches Tests or ODIs before 2025 other than those two.
* **21 December.** OddsPortal's host is allowed now, but its terms forbid scraping, so that collection stopped. An
  importer for Betfair's files waits for a download, and so does one for a free table of ODI closing odds from 2023.
  Paid history that covers Tests from June 2020 costs about $30 (all in the last section).

## Sources

| Source | What it holds for cricket | Access | Verdict |
|---|---|---|---|
| OddsPapi `/historical-odds` | Every price change at about 25 bookmakers. Pinnacle and Betfair from March 2026, the rest from May 2026. Nothing for the January 2026 Test at any book | Key in `ODDSPAPIKEY`; history is uncounted, fixture lists are counted (250 a month) | Tests captured at 23 bookmakers. IPL 2026 captured at two. ODIs not captured: listing them costs 25 to 30 counted requests |
| Kalshi | One-minute candles. Tests from December 2025, IPL 2026, ODIs (`KXCRICKETODIMATCH`, `KXODIMATCH`), T20Is, leagues, county and Shield matches, Test innings totals | Public, tight rate limit (an hour of retries for 89 events) | Tests and ODIs captured |
| Polymarket | Book midpoint history. Three Tests in 2022, Tests from 2025, ODIs from August 2025 (95 between Test nations), IPL 2025 | Public | Tests and ODIs captured. History gets coarser with age (below) |
| OddsPortal (site) | Closing odds, average and best, per match: ODIs and IPL from about 2009, Tests, T20Is | Host allowed since 21 December | Its terms forbid scraping without consent (last section): not used |
| OddsPortal IPL scrape on GitHub (`reactiv/delphi`, `cricket/data/odds/oddsportal_cricket.csv`) | 1,055 IPL matches, 2010 to April 2026, one pair of closing odds each | Public file | Checked below. No licence in that repository, and itself a scrape of a site that forbids it: used for numbers, not copied in |
| Betfair historical data (historicdata.betfair.com) | Every exchange market. The free Basic tier has one-minute last traded prices | Betfair login | Not reachable from here; the importer is `models/intl/market/betfair_archive.py`. The most reliable deep source: real trades with timestamps, so pre-toss and post-toss can be separated |
| ESPN (`site.api.espn.com`) | No odds. Scheduled start times, keyed by the same match id as Cricsheet | Public | Used to check every market's start (below) |
| The Odds API | Snapshots of every listed match at several bookmakers, every ten minutes (five since September 2022). Its [cricket page](https://the-odds-api.com/sports/cricket-odds.html) dates the history from 6 June 2020 for Tests, 6 July 2020 for ODIs and 18 September 2020 for the IPL | Paid plans only, from $30 a month for 20,000 credits; a snapshot costs 10 credits per region and market | Not used. The cheapest deep source for Tests (last section) |
| Wayback Machine | Old pages of odds sites | Allowed, but every connection resets after about 12 seconds | Unreachable (tried on two days) |
| AusSportsBetting | Big Bash only | Its `www` host is not allowed | No Tests, ODIs or IPL |
| Bet Better, "Closing odds vs results across 14 sports leagues, 2021-2026" ([Mendeley Data](https://data.mendeley.com/datasets/5mygfmbjsj/1), 1 November 2026) | Margin-free closing chance of the home side, three or more bookmakers averaged, beside the result. The cricket table (42 KB) covers ODIs, T20Is and The Hundred, 2023 to 2026. No Tests, no IPL | CC BY 4.0. The site answers a program's request for the file with a browser check, so the owner downloaded it (28 December) | In `data/markets/betbetter/`. 250 of the 526 held-out ODIs since 2023 have a price in it; [the result](cricket-odi-closing-odds-2026-12-28.md) |
| Other GitHub repositories | About 25 read after searching names, descriptions and READMEs. Two hold odds: a log of The Odds API for ODIs, T20Is and the Big Bash from 11 November 2026, and four one-day snapshots from April 2026 | Public files | Too short to use |

GitHub search terms: cricket odds, cricket betting odds dataset, oddsportal cricket, betfair cricket, ipl odds,
test cricket betting, cricket bookmaker, t20 betting odds, and the same in READMEs with closing odds, historical
odds, Betfair historical data, the-odds-api, Pinnacle.

Web searches on 21 December for cricket odds on Kaggle, Hugging Face, Zenodo, figshare, OSF, Dataverse and Mendeley
Data, in academic papers, and among odds APIs turned up the Bet Better set above and nothing else free: Kaggle's
cricket sets hold no odds, a second Bet Better set ([line movement](https://data.mendeley.com/datasets/pdsxx5dgbw/1))
is averages from summer 2026 with no games in it, and I saw no download offered with the papers found (one-day cricket
on Betfair, Tests against bookmakers).

## What others report from Betfair's archive

Three public projects load Betfair's historical cricket files (2021 to 2026). None publishes the prices. One
(`georgenegus/cricket-win-probability`) links 7,125 matches to Cricsheet and reports, for 197 Tests from July
2021 to November 2026, a three-way log loss of 0.860 for the closing price against 0.869 for its own Elo-based
pre-match model. That is a published number, not data in hand, and the match set is theirs. It is the only outside
figure for how well a Test closing line forecasts.

## The IPL closing-odds file

Keyed to Cricsheet by the two franchises and a date within two days: 1,041 of 1,055 dated rows match (1,036 on
the same day; the 14 that do not are from 2011). Seasons 2010 to 2025 are nearly complete, plus the first 15
matches of 2026. The odds were converted from fractional display, so they sit on a coarse grid, and 143 rows have a
margin below zero or above 12% and are dropped.

Against the prices captured here for the same matches (margin-free probability of the first side; the 24-hour
row is from the raw OddsPapi captures, which hold more states than the tracked table):

| Compared with | Matches | Median absolute difference | Correlation |
|---|---|---|---|
| Betfair, 10 minutes before the start | 14 | 0.0065 | 0.977 |
| Pinnacle, 10 minutes before the start | 13 | 0.0091 | 0.990 |
| Betfair or Pinnacle, 3 hours before | 14 | 0.019 | 0.94 |
| Polymarket, 3 hours before (2025) | 8 | 0.028 | 0.93 |
| Betfair or Pinnacle, 24 hours before | 15 | 0.026 to 0.029 | |

So the file is the post-toss closing price with rounding noise. It can stand in for a post-toss market from 2010
to 2025. It is not a pre-toss price.

How well that closing line forecasts (886 decided matches with a sane margin;
`python -m models.ipl.market.closing_file PATH_TO_FILE` reproduces this table and all but the last row of the one above):

| Seasons | Matches | Log loss | Minus a coin (95% interval) | Favourite priced | Favourite won |
|---|---|---|---|---|---|
| 2010-2026 | 886 | 0.6880 | -0.0052 [-0.0153, +0.0048] | 56.3% | 54.9% |
| 2010-2014 | 294 | 0.6759 | -0.0172 [-0.0381, +0.0043] | 57.8% | 57.8% |
| 2015-2019 | 244 | 0.6951 | +0.0020 [-0.0179, +0.0229] | 56.6% | 55.3% |
| 2020-2022 | 146 | 0.6956 | +0.0025 [-0.0159, +0.0211] | 54.5% | 50.0% |
| 2023-2025 | 191 | 0.6910 | -0.0022 [-0.0193, +0.0155] | 54.9% | 53.4% |

Over sixteen seasons the IPL closing line is not distinguishable from a coin, and since 2015 it sits on one. The
IPL model's post-toss log loss on 2024-26 is 0.6929 on 210 matches, also a coin. There is little in IPL match
winners for a pre-match model to find, and 210 matches could not show a gain of the size the market manages.
Tests and ODIs, where favourites are real, are where a better model can be measured.

The next use of the file: pair it with the IPL process forecasts for 2024 and 2025. IPL 2024 has no other market
price, and Polymarket's 2025 detail is gone (below). That needs the IPL walk-forward rebuilt, which was not done
today.

## Polymarket history gets coarser with age

Bucket length in the 24 hours before the start, by the month of the match (ODI result markets, read 20 December
2026):

| Match month | Events | Bucket | Median points in the last 24 hours |
|---|---|---|---|
| September 2025 to June 2026 | 43 | 3 hours (3 events have no rows) | 2 |
| July, August 2026 | 12 | 3 hours | 7 |
| September 2026 | 11 | 3 hours for 5, 30 minutes for 6 | 49 |
| October 2026 | 12 | 30 minutes for 6, 5 minutes for 6 | 169 |
| November, December 2026 | 14 | 5 minutes | 289 |

So a market keeps 5-minute detail for about two months, 30-minute for a third, and 3-hour after that. IPL 2025
markets now come back as one 3-hour bucket every 12 hours (buckets starting at 00:00 and 12:00 UTC), so only nine
afternoon fixtures of 2025 have a price three hours before the start, and none ten minutes before. The earlier
minute-level capture of 45 matches was never committed.

The same happened to a Test: South Africa v Australia of 18 October was first captured in 5-minute buckets and
came back in 30-minute buckets on 20 December, moving its closing two-way price from 0.419 to 0.481. The collectors
now keep the first capture of a closed event and never fetch it again. A capture has to be made within two months
of the match to be worth much.

Polymarket's older history endpoint (`clob.polymarket.com/prices-history`) now answers 410 Gone; the collectors use
`data-api.polymarket.com/v2/prices-history`, whose rows are the midpoint of the bucket that starts at the row's
time, plus a last row with the settlement value, which is dropped.

## Start times and keys

A price "three hours before the start" is only as good as the start. Three kinds of error turned up:

* **Kalshi keeps the original schedule.** Tickers carry the scheduled hour and do not move when the match does.
  West Indies v Pakistan (Test, 25 July 2026) is listed an hour late, so its closing price had been read an hour
  into play. Three ODIs are listed late: New Zealand v Bangladesh of 17 April by seven hours (the date-only series
  infers the hour from the expiry), Bangladesh v Zimbabwe of 9 July by two, and Bangladesh v South Africa of
  1 December by three and a half, after ESPN moved that start from 11:30 to 08:00 UTC four days before.
* **Bookmakers list the toss.** 48 of 512 Test markets give a start 30 minutes before the first ball.
* **Polymarket lists some starts early,** by 4.5 to 6 hours for Pakistan v Sri Lanka (11 November 2025), three
  Sri Lanka v England ODIs (January 2026) and Zimbabwe v Bangladesh (17 October 2026).

ESPN's cricket score panel gives the scheduled start of each match under the match id Cricsheet uses, and a
series scoreboard fills the matches the panel leaves out. It has 254 of the 266 Tests and ODIs between Test
nations since August 2024 (`python -m models.intl.market.starts fetch`, written to `data/markets/starts.csv`).
Both price tables now read every state at the earlier of the market's start and ESPN's. Neither alone is safe:
ESPN is the later of the two wherever a book lists the toss.

**A wrong key.** Pakistan v Sri Lanka ODIs of 13 and 15 November 2025 were each played a day late. Keyed by the
two sides and a start within a day, Polymarket's "Game 3" market had been attached to the second match and "Game
2" to nothing. ODI markets are now keyed by a start within 15 hours of the scheduled day, and a postponed match by
when its winner was declared. Each keyed market's declared winner is checked against Cricsheet's: all 138 agree.

**A dead quote.** One Kalshi ODI stood at 0.05 bid, 0.95 offered with ten contracts traded. A quote whose bid-ask
spread is above 0.10 is no longer a price; that rule removed 7 of 407 ODI rows.

## ODI prices

82 ODIs between Test nations, 2 September 2025 to 19 December 2026: 62 at Kalshi, 76 at Polymarket, 56 at both.
The two agree to a median 0.0085 a day out, 0.010 three hours out and 0.012 after the toss. 39 markets are
unmatched: 28 involve Afghanistan, whose men's matches Cricsheet withholds as a policy; five Kalshi events of
December 2025 and January 2026 have no match in Cricsheet (probably under-19 fixtures); two West Indies v Sri Lanka ODIs of June 2026 are
missing from Cricsheet (four markets); New Zealand v India of 10 November 2026 was abandoned (two markets). The
same policy means neither model can forecast a match against Afghanistan.

The ODI model has no match-level walk-forward, so the first thing scored against these prices is a results-only
Elo, as declared in [cricket-odi-elo-declaration-2026-12-20.md](cricket-odi-elo-declaration-2026-12-20.md). Elo
was tuned on 1,827 decided ODIs from 2008 to July 2025 (K 32, home 80, regression 0.05; K sits at the top of the
declared grid). On the 82 priced ODIs, all decided:

| State | ODIs | Elo | Market | Coin | Elo minus market | Even blend minus market | Market minus coin | Favourite priced | Won |
|---|---|---|---|---|---|---|---|---|---|
| 3 hours before (headline) | 82 | 0.684 | 0.676 | 0.693 | +0.008 [-0.062, +0.077] | -0.009 [-0.045, +0.026] | -0.017 [-0.096, +0.066] | 64.5% | 56.1% |
| 24 hours before | 78 | 0.682 | 0.673 | 0.693 | +0.008 [-0.063, +0.078] | -0.010 [-0.046, +0.026] | -0.020 [-0.103, +0.072] | 64.9% | 56.4% |
| 10 minutes before | 82 | 0.684 | 0.674 | 0.693 | +0.010 [-0.061, +0.081] | -0.008 [-0.045, +0.027] | -0.020 [-0.099, +0.063] | 64.9% | 54.9% |

On these 82 ODIs neither Elo nor the market can be told from a coin, and Elo cannot be told from the market. Over
2025-26 the market's ODI favourites, priced at 64.5%, won 56%; the Test closing favourites of the other report,
priced at 70%, won 59% on 34. Both are short samples, not a finding, but they say the recent market has not been
hard to match on these sides.

## A forward record

The Schedule sheets (`docs/models/{test,odi}/data/schedule.json`) have been rebuilt and committed twice a day since
20 November, each with a projection for every upcoming match. Their git history is a record of what the published
models said before each match, made without hindsight. `python -m models.intl.market.ledger fetch` saves all 100
versions (52 Test, 48 ODI); `build` takes, for each match, the last projection published before its start and sets
it beside the result and the market (`data/markets/ledger.csv`).

So far: 69 matches with a projection, 15 played (3 Tests, 12 ODIs). On the six ODIs with a price the published
projection has log loss 0.467 against the market's 0.462 a day out, 0.453 three hours out and 0.446 after the toss.
That is a record, not a test; it becomes one as matches accumulate. One thing it shows already: the published ODI
projection barely moves within a series (South Africa v Bangladesh 0.761, 0.758, 0.757; India v Sri Lanka 0.763,
0.763, 0.764, while the market ranged from 0.82 to 0.84 and from 0.72 to 0.79), because the published ratings are
not refitted between matches.

## What was captured, and where it is

| Set | Raw responses | Tracked |
|---|---|---|
| Tests: 21 more bookmakers | `data/raw/markets/test/oddspapi/books/` (203 files) | `data/markets/test/raw_captures.tar` (16 MB), `prices.csv.gz` (805 rows, 47 Tests) |
| ODIs: Kalshi and Polymarket | `data/raw/markets/odi/{kalshi,polymarket}/` (89 Kalshi events, 92 Polymarket events) | `data/markets/odi/raw_captures.tar` (2.3 MB), `prices.csv.gz` (400 rows, 82 ODIs), `unmatched.csv`, `elo_vs_market.csv` |
| IPL 2026: Pinnacle, Betfair; IPL 2025: Polymarket (3-hour buckets) | `data/raw/markets/oddspapi/` (73 fixtures, 41 MB), `data/raw/markets/polymarket/` | `data/markets/ipl/prices.csv.gz` (642 rows, 81 fixtures) only. The OddsPapi files are mostly the exchange's in-play ticks and are too large to track; OddsPapi still serves them |
| Scheduled starts | `data/raw/markets/starts/espn/` (406 responses) | `data/markets/starts.csv` (321 matches) |
| Published projections | `data/raw/markets/ledger/` (100 sheets) | `data/markets/ledger.csv` |

## What each source still needs

1. **OddsPortal: its owner's consent.** The host was allowed on 21 December and a test collection began: 20 season
   lists and about 120 match pages, one at a time. Then I read the site's terms. Clause 2.10 permits "no extraction
   (copying) or exploitation (making available to the public) of the Database Content" without consent; clause 2.11
   forbids burdening the site "with automated requests" and using its content "by embedding, aggregating, scraping or
   recreating it". Its robots.txt also shuts out the feed that carries the odds. The collection stopped there: nothing
   from it is in this repo or in any result. The lists show Test odds from December 2019, all but the first year of the
   sixteen folds.
2. **Betfair archive: a login.** This is the best free route. On historicdata.betfair.com choose Cricket, the Basic plan
   (free) and any dates from 2016, download, and put the `.tar` in `data/raw/markets/betfair/` (git ignores it) or
   on Google Drive. Then `python -m models.intl.market.betfair_archive data/raw/markets/betfair` writes Test, ODI and
   IPL price tables in the layouts the scorers read. The IPL table would also replace the third-party closing-odds
   file with dated trades. The importer has been tested on made-up cricket files and on the message
   structure of one real Basic file, not on a real cricket file. Betfair licenses the files to the account that
   downloads them, so neither they nor the tables are tracked.
3. **OddsPapi ODIs.** 25 to 30 counted requests list the 2026 ODI fixtures; their history at Pinnacle, Betfair
   and the other bookmakers is then free. They would price the same 2026 matches Kalshi and Polymarket already do.
4. **Bet Better's cricket table: done on 28 December.** The owner downloaded it, `python -m models.intl.market.betbetter`
   keyed all 250 rows that fall in the ODI walk-forward, and the declared test ran once: the published model is level with
   the closing price, +0.003 [−0.028, +0.034] in log loss, and has not beaten it
   ([report](cricket-odi-closing-odds-2026-12-28.md)). 260 of the 526 held-out ODIs since 2023 still have no price.
5. **The Odds API: a paid month and a key.** Since June 2020 there have been 251 Tests (217 with a winner), and the
   ODI walk-forward holds 526 matches. Two snapshots of each, a day before and at the close, come to about 15,500
   credits, inside one $30 month. On 217 decided Tests the blend's interval against the close would be about 0.023
   either side, against 0.057 on the 34 priced now; on 526 ODIs the model's would be about 0.016, against 0.05. The
   dates and prices here are from search results for the provider's own pages, which this environment cannot open;
   check them before paying. The collector is not written: it needs the key and `api.the-odds-api.com` allowed.

## 30 December: a second search

Asked for by the owner after Betfair's archive fell away (Betfair blocks Canada). One new free source for prices, none for
older Tests.

**Polymarket's trades.** `/v2/trades` lists every fill to the second for three years, where `/v2/prices-history` fades to three-hour
buckets. `python -m models.intl.market.poly_trades fetch`, then `table`, writes `data/markets/poly_trades/`: 30,181 trades made before
the first ball, and a price 24 hours, 3 hours and 10 minutes before it. A price is the mean of the latest trades that add up to $25.

| | Matches priced 10 minutes before | Of these, traded after the toss | What is new |
|---|---|---|---|
| IPL 2025 | 71 | 69 | The tracked table had nine, three hours before the start, and none at the close |
| ODIs | 86 | 85 | Closer prices for matches already held. Two of India's ODIs in Sri Lanka (August 2024) are the only new ones a model can be scored on |
| Tests | 37 | 25 | Two new Tests (Australia v India, January 2025; England v India, June 2025). Too little is traded for the rest |

Checks:

* **Winners.** Of the 197 matches with a price at any time, Cricsheet holds 183. The market paid Cricsheet's winner in 179 and paid half
  each in the other four (a tie and three no results).
* **Against the other sources,** ten minutes before the start (median gap to the median of the others). The bucketed history is what
  the tracked tables hold.

| | Matches | From trades | From buckets |
|---|---|---|---|
| ODIs, all | 55 | 0.008 | 0.012 |
| ODIs before September 2026 | 24 | 0.007 | 0.025 |
| Tests, all | 25 | 0.013 | 0.015 |
| Tests before September 2026 | 13 | 0.016 | 0.028 |

* **IPL 2025 against the OddsPortal closing file:** median gap 0.012 on 63 matches, correlation 0.978. A day before the start the IPL
  market was too thin to use: 25 matches, correlation 0.52, and one price of 0.06 where the file closes at 0.53.
* **A fresh review** recomputed the first version from the raw trades. It found no price from during play and no wrong match or side. It
  did find prices set by one-dollar trades, and seven ODIs and an IPL match read hours early because Polymarket had listed the wrong
  start. Both are fixed: the $25 rule, and ESPN's start in place of a listing more than an hour from it.

Nothing has been scored against these prices yet. A test on them has to be declared first, and the ODIs and Tests are mostly matches the
models have already met at other sources.

**What else was looked at**

| Source | What it holds | Verdict |
|---|---|---|
| Newspaper previews (Racing Post, Sporting Life, Before You Bet) | A Test's three prices sometimes appear in the text | Eight read: one gave all three. Too few, and the ones that quote a price are not a random sample |
| [Raw Sports Vault](https://rawsportsvault.com/cricket/packages) | "Opening and closing lines from 20+ bookmakers", 2018-2026, T20, ODI and Test, $99 once | No company named, no source given, no count of Tests. Not to be bought before its free ten-row sample is checked |
| [BettingIsCool](https://api.bettingiscool.com/) | Pinnacle, cricket match odds, January 2021 to June 2025 | €99 a month. Sharper than an average, dearer than The Odds API |
| [The Odds API](https://the-odds-api.com/historical-odds-data/) | Its own coverage table confirms Tests from 6 June 2020, ODIs from 6 July 2020, IPL from 18 September 2020 | Paid. Its free plan can list which old matches it holds. Still the cheapest route I trust to older Tests |
| [Odds-API.io](https://odds-api.io/historical-odds-api) | Closing odds from December 2025, 413 cricket leagues | New free keys are paused, and it starts after what is needed |
| [Betfair's data scientists](https://betfair-datascientists.github.io/data/dataListing/) | Free files for the men's and women's Big Bash from 2020 | No Tests, ODIs or IPL |
| [Decimal Data Group](https://www.decimaldatagroup.com/historical) | Ball-by-ball prices, several formats | Price on request |
| Melbourne "Datathon" set | All Betfair bets on the 2015 World Cup | Never made public |
| An ODI project on GitHub (`shaon842`) | Says it uses 1,192 priced ODIs | The odds are not in the repository and their source is not named |
| Wayback Machine | | Answers 429 (too many requests) |
| SX Bet (`api.sx.bet`) | A betting exchange. It lists leagues for Tests, the IPL and World Cups | Markets open now can be read. The path its own client uses for past trades answers 404, so no history |
