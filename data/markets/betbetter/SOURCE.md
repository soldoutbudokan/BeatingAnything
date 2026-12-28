# Bet Better's cricket closing odds

`cricket_2023_2026_closing_prices_vs_results.csv`, as downloaded: 424 matches from 9 January 2023 to 27 October 2026 (250 men's ODIs, 94 of the
Caribbean Premier League, 58 of The Hundred, 22 T20 internationals). One row a match: the home side's closing chance with each bookmaker's margin
removed, averaged over three or more bookmakers, and who won. The two score columns are empty.

Edward Glush (Bet Better), "Closing odds vs results across 14 sports leagues, 2021-2026", Mendeley Data, version 1 (2026),
[doi 10.17632/5mygfmbjsj.1](https://data.mendeley.com/datasets/5mygfmbjsj/1). Licence: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
The file is unchanged: 42,405 bytes, sha256 `546b3479323d96925a44eeb67d723456f0210d17824fe3841beb02ea79393960`, as the publisher lists it.

Read by `models/intl/market/betbetter.py`; the ODIs keyed to Cricsheet's matches are in `data/markets/odi/betbetter.csv`.
