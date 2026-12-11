"""Declared break hypotheses for the Test model (stream 3).

Written on 2026-12-11 from the reports listed in `source`, BEFORE any outcome in the windows below was computed.
Each entry fixes the measure, the windows, the target and control groups, and the expected sign. The test script
(`test_breaks.py`) reads this list and does not change it. Anything changed after the first run is logged in
`AMENDMENTS` with the reason.

Conventions
-----------
* Windows are [start, end) dates on the match start date.
* `target` and `control` are filters understood by `common.select` (host countries, batting team, bowling team...).
* Measures (all on the log scale, so effects read as proportional changes):
    log_rpw          runs per dismissal (all dismissals incl. run outs)
    log_rr           runs per ball
    log_wr_pace      bowler wickets per pace ball
    log_wr_spin      bowler wickets per spin ball
    log_lbw_vs_bowled  log(LBW per ball) minus log(bowled per ball) (bowled is the placebo kind)
    log_bnd_vs_run   log(boundaries per ball) minus log(1-3 run strokes per ball)
    log_pace_vs_spin log(pace wicket rate) minus log(spin wicket rate)
    draw_share       share of matches drawn (match level, not log)
    home_edge        log rpw of the home batting side minus log rpw of the away batting side
    lbw_home_vs_away log LBW rate of home bowlers minus that of away bowlers (minus the same for bowled)
  Residual analogues (model's in-sample residuals, 2016 on): r_log_rpw = log(R/XR) - log(W/XW), r_log_rr =
  log(R/XR), r_log_wr_spin / r_log_wr_pace = log(Wb/XWb) on that bowling type.
* The effect is a difference in differences: (target post - target pre) - (control post - control pre). With no
  control group the effect is the plain post - pre change (marked "no control").
* Standard errors: bootstrap over matches (clustered by match), 1000 draws, resampled within each period.
* Pass rule (declared): |z| >= 1.96 in the expected direction on the PRIMARY measure. Holm correction across the
  declared list is reported as well. "Model misses it" if the residual DiD on the primary measure is also
  significant in the same direction.
"""
# %% declared list

H = [
    dict(id="H01", name="Kookaburra reinforced seam, Australia", date="2021-12-01", scope="host: Australia (ball)",
         source="https://www.espncricinfo.com/ci/content/story/1510752.html ; https://www.wisden.com/series/australia-vs-india-m-202425/cricket-news/explained-how-the-2021-kookaburra-update-helped-nuke-batting-averages-worldwide",
         what="Kookaburra added a plastic lining under the seam and a double lacquer coat; ESPNcricinfo says first used "
              "in Tests in Australia in the 2021-22 Ashes (first Test 8 Dec 2021).",
         pre=("2016-07-01", "2021-12-01"), post=("2021-12-01", "2026-12-01"),
         target=dict(host=["Australia"]), control=dict(host_not=["Australia"]),
         primary="log_wr_pace", expect=+1, secondary=["log_rpw"], expect2=[-1], resid=True),
    dict(id="H02", name="Kookaburra change, all Kookaburra hosts vs Dukes/SG hosts", date="2021-12-01",
         scope="hosts: Australia, New Zealand, South Africa, Pakistan, Sri Lanka, Zimbabwe vs England, West Indies, India, Ireland",
         source="https://www.espncricinfo.com/ci/content/story/1510752.html",
         what="Same ball change; reports say top-order averages fell in Australia, New Zealand, South Africa and "
              "Bangladesh. When boards other than Australia took the new batch is not sourced (unverified); same date used.",
         pre=("2016-07-01", "2021-12-01"), post=("2021-12-01", "2026-12-01"),
         target=dict(host=["Australia", "New Zealand", "South Africa", "Pakistan", "Sri Lanka", "Zimbabwe"]),
         control=dict(host=["England", "West Indies", "India", "Ireland"]),
         primary="log_wr_pace", expect=+1, secondary=["log_rpw"], expect2=[-1], resid=True),
    dict(id="H03", name="Saliva ban (interim June 2020, permanent Oct 2022)", date="2020-07-08", scope="global",
         source="https://www.icc-cricket.com/news/interim-regulation-changes-approved ; https://www.icc-cricket.com/news/icc-announces-changes-to-playing-conditions",
         what="ICC barred saliva on the ball (ratified 9 Jun 2020; first Test after, 8 Jul 2020). Expect less swing, "
              "so pace wickets fall relative to spin. Confounded with Covid, non-neutral umpires and the Kookaburra change.",
         pre=("2017-07-01", "2020-04-01"), post=("2020-07-08", "2023-07-08"),
         target=dict(), control=None,
         primary="log_pace_vs_spin", expect=-1, secondary=["log_rpw"], expect2=[+1], resid=True),
    dict(id="H04", name="Home (non-neutral) umpires, July 2020 to April 2022", date="2020-07-08", scope="global, home bowlers",
         source="https://www.icc-cricket.com/news/interim-regulation-changes-approved ; https://www.espncricinfo.com/ci/content/story/1310322.html",
         what="Neutral-umpire requirement lifted June 2020; ICC ratified a return to mostly neutral Test officials "
              "in April 2022. Expect home bowlers' LBW rate to rise relative to away bowlers' (bowled as placebo).",
         pre=("2016-10-01", "2020-04-01"), post=("2020-07-08", "2022-05-01"),
         target=dict(), control=None, post2=("2022-05-01", "2026-12-01"),
         primary="lbw_home_vs_away", expect=+1, secondary=[], expect2=[], resid=False),
    dict(id="H05", name="Covid era home edge (bubbles, empty grounds), July 2020 to April 2022", date="2020-07-08",
         scope="global, home edge",
         source="https://www.icc-cricket.com/news/interim-regulation-changes-approved",
         what="Bio-bubbles, few crowds, home umpires. Direction not obvious: fewer crowds (smaller edge) vs home "
              "umpires and short tours (larger edge). Declared two-sided; expect sign set to +1 (home umpires, short tours).",
         pre=("2016-10-01", "2020-04-01"), post=("2020-07-08", "2022-05-01"),
         target=dict(), control=None,
         primary="home_edge", expect=+1, secondary=[], expect2=[], resid=True),
    dict(id="H06", name="DRS umpire's call margin cut (Oct 2016)", date="2016-10-01", scope="global",
         source="https://www.espncricinfo.com/ci-icc/content/story/1031741.html ; https://www.espncricinfo.com/print/story/1058755",
         what="From 1 Oct 2016 a review needs half the ball inside the outside edges of off and leg stump, not the "
              "middle of them. Expect more LBWs per ball; bowled is the placebo.",
         pre=("2013-10-01", "2016-10-01"), post=("2016-10-01", "2019-10-01"),
         target=dict(), control=None,
         primary="log_lbw_vs_bowled", expect=+1, secondary=[], expect2=[], resid=False),
    dict(id="H07", name="DRS wicket zone raised to top of bails (April 2021)", date="2021-04-21", scope="global",
         source="https://www.espncricinfo.com/print/story/1257516",
         what="ICC (1 Apr 2021) raised the LBW review zone height to the top of the bails. Exact start date of the "
              "playing condition not sourced (first Test after the announcement used, 21 Apr 2021).",
         pre=("2018-04-21", "2021-04-21"), post=("2021-04-21", "2024-04-21"),
         target=dict(), control=None,
         primary="log_lbw_vs_bowled", expect=+1, secondary=[], expect2=[], resid=False),
    dict(id="H08", name="Bat edge and depth limits (28 Sep 2017)", date="2017-09-28", scope="global",
         source="https://www.icc-cricket.com/news/new-playing-conditions-set-to-be-introduced",
         what="Edges capped at 40mm, depth at 67mm for series from 28 Sep 2017. Expect fewer boundaries relative to "
              "run strokes.",
         pre=("2014-09-28", "2017-09-28"), post=("2017-09-28", "2020-09-28"),
         target=dict(), control=None,
         primary="log_bnd_vs_run", expect=-1, secondary=["log_rpw"], expect2=[-1], resid=True),
    dict(id="H09", name="World Test Championship from 1 Aug 2019", date="2019-08-01", scope="global",
         source="https://ashes.ecb.co.uk/news/1296623/inaugural-icc-world-test-championship-to-begin-at-edgbaston",
         what="Points for results, a third for a draw. Expect fewer draws and faster scoring. Confounded with Covid "
              "and later changes; non-WTC Tests (Afghanistan, Ireland, Zimbabwe) are too few for a control.",
         pre=("2015-08-01", "2019-08-01"), post=("2019-08-01", "2023-08-01"),
         target=dict(), control=None,
         primary="draw_share", expect=-1, secondary=["log_rr"], expect2=[+1], resid=True),
    dict(id="H10", name="Home edge shrinks (2023 on vs 2017-2020)", date="2023-01-01", scope="global, home edge",
         source="CRICKET-TEST-PLAN.md, known fault 2 (raw edge 36% 2017-20, 21% 2021-22, 4-13% since). Not an outside report: already seen, so confirmatory only.",
         what="No single cause reported. Tested so the spec can say whether the fixed `ha` term needs an era split.",
         pre=("2017-01-01", "2021-01-01"), post=("2023-01-01", "2026-12-01"),
         target=dict(), control=None,
         primary="home_edge", expect=-1, secondary=[], expect2=[], resid=True),
    dict(id="H11", name="India turning pitches from Feb 2021", date="2021-02-01", scope="host: India",
         source="https://www.espncricinfo.com/print/story/1254786 ; https://www.espncricinfo.com/print/story/1250862",
         what="Chennai and Ahmedabad v England (Feb 2021) were sharp turners; Ahmedabad rated 'average'. A lasting "
              "BCCI pitch policy is NOT sourced (unverified); tested as a host-level shift.",
         pre=("2016-07-01", "2021-02-01"), post=("2021-02-01", "2026-12-01"),
         target=dict(host=["India"]), control=dict(host_not=["India"]),
         primary="log_wr_spin", expect=+1, secondary=["log_rpw"], expect2=[-1], resid=True),
    dict(id="H12", name="Pakistan flat pitches, 2022", date="2022-03-01", scope="host: Pakistan",
         source="https://www.espncricinfo.com/page2/content/story/1304793.html ; https://www.espn.com/cricket/story/_/id/35242929/pak-vs-eng-2022-23-test-series-rawalpindi-pitch-earns-second-average-rating-2022",
         what="Rawalpindi rated below average twice in 2022 (v Australia March, v England December).",
         pre=("2019-12-01", "2022-03-01"), post=("2022-03-01", "2023-01-15"),
         target=dict(host=["Pakistan"]), control=dict(host_not=["Pakistan"]),
         primary="log_rpw", expect=+1, secondary=["draw_share"], expect2=[+1], resid=True),
    dict(id="H13", name="Pakistan spin pitches from Oct 2024", date="2024-10-15", scope="host: Pakistan",
         source="https://www.espncricinfo.com/ci/content/story/1455093.html ; https://www.espncricinfo.com/ci/content/story/1455250.html",
         what="Pakistan re-used the Multan pitch for the second Test v England (15 Oct 2024); assistant coach said "
              "spin pitches were the plan.",
         pre=("2022-03-01", "2024-10-15"), post=("2024-10-15", "2026-12-01"),
         target=dict(host=["Pakistan"]), control=dict(host_not=["Pakistan"]),
         primary="log_wr_spin", expect=+1, secondary=["log_wr_pace", "log_rpw"], expect2=[-1, -1], resid=True),
    dict(id="H14", name="England flatter home pitches from June 2022 (visitors' batting)", date="2022-06-02",
         scope="host: England",
         source="https://www.thedailystar.net/node/3295106 ; https://www.espncricinfo.com/ci/content/story/1510752.html",
         what="Stokes asked for 'flat, fast' pitches (2023 Ashes); batting averages in England rose from 30.9 "
              "(2018-21) to 38.9 (2022 on). Measured on the visiting side's batting so England's own batting "
              "style (H15) does not drive it; control: visiting sides batting in other hosts.",
         pre=("2018-06-01", "2022-06-02"), post=("2022-06-02", "2026-12-01"),
         target=dict(host=["England"], away_bat=True), control=dict(host_not=["England"], away_bat=True),
         primary="log_rpw", expect=+1, secondary=["log_rr"], expect2=[+1], resid=True),
    dict(id="H15", name="England batting under McCullum and Stokes from June 2022", date="2022-06-02",
         scope="team: England batting",
         source="https://www.icc-cricket.com/news/brendon-mccullum-appointed-england-mens-test-head-coach",
         what="Stokes captain from 28 Apr 2022, McCullum coach from 12 May 2022; first Test 2 Jun 2022. Expect a "
              "much higher scoring rate.",
         pre=("2018-06-01", "2022-06-02"), post=("2022-06-02", "2026-07-01"),
         target=dict(bat=["England"]), control=dict(bat_not=["England"]),
         primary="log_rr", expect=+1, secondary=["log_rpw"], expect2=[+1], resid=True),
    dict(id="H16", name="South Africa under Shukri Conrad from Feb 2023", date="2023-02-28", scope="team: South Africa",
         source="https://www.icc-cricket.com/news/south-africa-announce-appointment-of-new-mens-team-head-coaches",
         what="Conrad named Test coach 17 Jan 2023; first Test 28 Feb 2023. Expect better batting (higher rpw).",
         pre=("2020-03-01", "2023-02-28"), post=("2023-02-28", "2026-12-01"),
         target=dict(bat=["South Africa"]), control=dict(bat_not=["South Africa"]),
         primary="log_rpw", expect=+1, secondary=["log_rr"], expect2=[+1], resid=True),
    dict(id="H17", name="India under Gambhir from Sep 2024", date="2024-09-19", scope="team: India",
         source="https://www.bcci.tv/news/article/mr-gautam-gambhir-appointed-as-head-coach-team-india-senior-men",
         what="Named head coach 9 Jul 2024; first Test 19 Sep 2024. Expect weaker batting (lower rpw) after a run "
              "of home defeats.",
         pre=("2021-09-01", "2024-09-19"), post=("2024-09-19", "2026-12-01"),
         target=dict(bat=["India"]), control=dict(bat_not=["India"]),
         primary="log_rpw", expect=-1, secondary=["log_rr"], expect2=[0], resid=True),
    dict(id="H18", name="Pakistan's UAE 'home' coded neutral (to Dec 2019)", date="2019-12-11", scope="team: Pakistan in UAE",
         source="https://www.espncricinfo.com/page2/content/story/1209620.html",
         what="Pakistan played home Tests in the UAE until Test cricket returned to Rawalpindi (11 Dec 2019). The "
              "frame codes UAE Tests as neutral, so the model gives Pakistan no home edge there. Expect Pakistan's "
              "batting minus fielding residual in UAE to be positive (a missed home edge). Residual-only test, 2016-2019.",
         pre=None, post=("2016-01-01", "2019-12-11"),
         target=dict(host=["United Arab Emirates"]), control=None,
         primary="pak_uae_edge_resid", expect=+1, secondary=[], expect2=[], resid=True),
    dict(id="H19", name="Soft Dukes balls in England, 2025", date="2025-06-01", scope="host: England (ball)",
         source="https://www.espncricinfo.com/ci/content/story/1494310.html ; https://www.tribuneindia.com/news/sports/india-england-tests-soft-dukes-ball-to-be-examined-after-complaints",
         what="Both sides complained the 2025 Dukes went soft and out of shape; maker announced a review (Jul 2025). "
              "Expect fewer pace wickets per ball in England in 2025.",
         pre=("2022-06-01", "2024-10-01"), post=("2025-06-01", "2025-10-01"),
         target=dict(host=["England"]), control=dict(host_not=["England"]),
         primary="log_wr_pace", expect=-1, secondary=["log_rpw"], expect2=[+1], resid=True),
]

NOT_TESTED = [
    dict(id="N01", name="Day-night pink-ball Tests", date="2015-11-27",
         source="https://www.espncricinfo.com/story/what-we--the-first-day-night-test-2015-1143576",
         why="The frame has no day-night flag; building one from a sourced list was out of scope for this pass."),
    dict(id="N02", name="SG ball seam change in India", date="unverified",
         source="https://www.espncricinfo.com/print/story/1250862",
         why="SG denied any change in 2021 ('nothing has changed in the seam'); no dated design change found."),
    dict(id="N03", name="Dukes 2019 / 2022 batch changes", date="unverified", source="",
         why="Only a passing mention of a 2022 Covid-leather batch; no dated source. Not declared."),
    dict(id="N04", name="WTC over-rate penalty halved for 2021-23", date="2021-08-04",
         source="https://www.cricket.com.au/news/3309668/england-india-docked-wtc-points-in-first-test",
         why="Affects points, not balls; no plausible ball-level effect to test."),
]

AMENDMENTS = []
