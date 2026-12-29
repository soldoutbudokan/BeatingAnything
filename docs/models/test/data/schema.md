# Data files

All under `data/`. Player ids are cricsheet register ids; an id starting `espn:` is a player in an announced XI
that cricsheet has no record of.

## schedule.json
`generated_utc`, `source`, `sims_per_fixture`, `fixtures[]`:

| field | meaning |
|---|---|
| `id`, `url` | ESPN event id and scorecard link |
| `date`, `start_utc`, `end_utc` | first day (local) and the feed's start and end times |
| `series`, `desc`, `status`, `status_text` | series name, "2nd Test", `pre` or `in`, the feed's status line |
| `A`, `B`, `home` | the two sides (home side first when the host is one of them) and which is at home (`A`, `B` or null) |
| `venue_name`, `city`, `country`, `venue`, `env_known` | the ground as the feed names it, its host country, the model's ground id (null if the model has no record of it) and whether the model has an environment for the country |
| `modelled`, `reason` | false with a reason when a side has no data |
| `lineups.A / .B` | `order` (11 ids, batting order), `plan` (bowling plan), `roles` and `names` for unrated players, `source` |
| `toss` | `winner`, `decision`, `bat_first` once known |
| `proj` | pre-match simulation: `p_A`, `p_B`, `p_draw`, `p_tie`, `match_runs`, `match_sixes`, `lead1_mean`, `overs_mean`, `day[]` (share ending on each day), and per side `bat_first_total`, `t1_mean`, `t1_q` (5/25/50/75/95th percentiles), `top_bat[]`, `top_bowl[]`; `elo_blend` (`weight`, `elo_p_A`, `as_of`, and the `simulator` `p_A`, `p_B` before blending) only when the Elo blend is switched on |
| `market` | what the exchanges quoted at `at`, before the match: `p_A`, `p_draw` (Tests), `p_B` (the middle of the best bid and offer, scaled to add up to 1, averaged over `from[]`: each exchange's `A`, `draw`, `B` as [bid, offer], its `volume` and the `unit` of that) |
| `raw` | the feed fields kept so a later run can retain the fixture if the feed drops out |

## teams.json
`teams[]` in rating order: `name`, `short`, `region`, `matches` (last 30 months), `last_match`, `default` and
`by_region.{asia,sena,other}` lineups (`order`, `plan`, `date`, `country`, `from_match`), `squad[]` (`id`, `name`,
`apps`, `last_app`, `bat_pos`, `usage` = share of the side's overs by ball phase), and `rating`
(`rank`, `win_pct_fm`, `draw_pct_fm`, `win_pct`, `bat_first_total`, `bowl_first_total`, `net_runs`).
`pairs_neutral[]` holds every pair's neutral-ground probabilities. `region_of` maps a host country to its conditions
group. A bowling plan entry is `{id, nb, mid, old}`: shares (%) of the overs with the new ball / middle / old ball.

## players.json
`players[]`: identity (`id`, `name`, `team`, `bat_hand`, `bowl_type`, `bowl_group`, `bowl_subtype`, `style_inferred`,
`age`, `last_played`, `in_squad`), then `bat` and `bowl` blocks. Each block has splits `all`, `p0`, `p1`, `p2`
(new ball / middle / old ball), and `pace` / `spin` / `home` / `away` (batting) or `rhb` / `lhb` / `home` / `away` (bowling). A batting split
holds `avg`, `sr`, `out_pct`, `bnd_pct`, `six_pct`, `dot_pct`, `rv100`; a bowling split `avg`, `econ`, `sr` (balls per
wicket), `wkt_pct`, `dot_pct`, `bnd_pct`, `rv_over`. `vs_avg` is the same metric minus the average player's on the
same deliveries, `sd` the posterior SDs, `by_type` the batter's record against each bowling type, `career` and
`recent` the raw record, `role`, and `inactive_factor` where a man's rating has shrunk for want of matches. Top level: `avg_bat`, `avg_bowl` (reference averages),
`phase_labels`, `runs_per_wicket_ref`, `ref_since`, `pool_since`.

## venues.json
`venues[]`: `venue` (id), `name`, `city`, `country`, `matches`, `matches_since_2019`, `last_match`, then for
`all`, `pace`, `spin`, `early`, `late`: `*_rpo` (runs per over), `*_wpo` (wickets per over), `*_rpw` (runs per
wicket), `*_spo` (sixes per over) and each with `_mult` against the average full-member ground. `countries[]` gives
the same for each host country without a ground term; `neutral_reference` the averages.

## sim_params.json
Everything `../cricket/sim.js` needs: situation tables (`base`, `ipw`, `bf`, `mo`, `mo_spin`, `pos12`, `lead3`, `need4`, `rr4`, `spell`, `tail`), bowling-type
tables, `env` per host country (plus `_default`), `venues`, `ha` (home advantage), `batters`, `bowlers`, role priors
and `team_prior` for unrated players, `extras`, `shock` (axes and Cholesky factors), `conditions` (pitch dials), `avail_q` (overs available by host country) and `flow` (declaration, follow-on and spell models).
Every vector has 11 entries in the order of `classes`.

## diagnostics.json, meta.json, ids.json, method.md
Diagnostics: `holdout`, `tuning[]`, `adopted`, `replay`, `shock`, `flow`. Meta: build stamp, counts, adopted settings,
file sizes, simulator speed. `ids.json`: `cricinfo` (ESPN / Cricinfo id to cricsheet id) and `names`.

## elo.json
Results-only Elo after every Test to `as_of` (the build's data cut-off): `K`, `H` (home points), `decay`, `ratings`
(side to rating). Read by `models/intl/elo_blend.py` only when `INTL_TEST_ELO_BLEND` is set; the published
projections are the simulator's alone otherwise.
