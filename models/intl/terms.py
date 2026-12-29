"""What each part of the ball model is, in words, and how far it moves a delivery: for the method page and the diagnostics."""
# %% imports
import numpy as np

from models.intl.config import CLASSES

# %% the terms of the ball model, as the fit has them
# block: (what the rows are, what they are for)
TERMS = {
    "io": ("innings x {over}", "how sides bat at each point of an innings"),
    "ipw": ("innings x phase x wickets down", "the same with wickets gone"),
    "cell": ("innings x {over} x wickets down", "departures from the two above"),
    "wk": ("wickets down", "what the wickets have in common over innings and phases"),
    "bf": ("phase x balls the batter has faced", "**settling in**: a new batter scores slower and gets out more"),
    "since": ("deliveries since a wicket x new or settled batter", "the balls after a wicket"),
    "mark": ("the batter's own score (from 0, 10, 30, 45, 50 ... 95, 98, 100 ...)", "playing for fifty and a hundred, and otherwise past them"),
    "pair": ("striker x partner, lower order", "who is in with whom when the tail bats"),
    "farm": ("who wants the strike x ball of the over", "refusing or stealing the single"),
    "had": ("ball of the over", ""),
    "fresh": ("a bowler's first ball; the rest of his first over", ""),
    "chase": ("phase x required run rate, second innings", "**chase pressure**"),
    "ev": ("a free hit; the last ball of a full first innings", ""),
    "rules": ("overs under field restrictions that no longer hold", "keeps matches before July 2015 from teaching today's rates; never simulated"),
    "mo": ("overs already bowled in the match", "**pitch wear**"),
    "mo_spin": ("the same x spin", "what wear adds for spinners"),
    "pos12": ("first innings: score x wickets; second: lead x wickets", "sides bat otherwise at 450 for 3 than at 150 for 3"),
    "lead3": ("third innings: lead x wickets", "setting a target"),
    "setup": ("third innings: lead x overs left in the match", "swinging before a declaration, blocking when behind"),
    "toss2": ("second innings: of the side that chose to field, or that was sent to field x overs bowled", "whether the pitch the captain saw stays as it was"),
    "toss": ("first innings: put in, or chose to bat x overs bowled", "what the captain who won the toss saw in the pitch"),
    "need4": ("fourth innings: runs needed x wickets", "**the chase or the block**"),
    "rr4": ("fourth innings: runs needed an over x overs left", "batting out time"),
    "spell": ("pace or spin x overs the bowler has already bowled", "tiredness"),
    "stumps": ("last over, five and fifteen of a day of 90 overs; first five of the next", "playing for the close"),
    "tail": ("a recognised batter with 7, 8 or 9 wickets down", ""),
    "sub": ("bowling type (eight)", "pace against spin, and kinds of each"),
    "sub_lhb": ("bowling type x left-handed batter", "the match-up of hands"),
    "sub_ph": ("bowling type x phase", ""),
    "spin_ov": ("spin x block of five overs", ""),
    "gs": ("calendar year", "**the era**; a walk: each year is tied to the one before"),
    "gs_ph": ("calendar year x phase", "a walk"),
    "gs_spin": ("calendar year x spin", "a walk"),
    "gs_ov": ("calendar year x block of five overs", "how the shape of an innings has moved; a walk"),
    "comp": ("host country", "**conditions**"),
    "comp_spin": ("host country x spin", ""),
    "comp_ph": ("host country x phase", ""),
    "cs": ("host country x season", "how a country's conditions drift; a walk"),
    "cs_spin": ("host country x season x spin", "a walk"),
    "venue": ("ground", "on top of its country"),
    "venue_late": ("ground x {late}", ""),
    "venue_spin": ("ground x spin", ""),
    "ha": ("side at home{signed}; the same x spin", "**home advantage**"),
    "own": ("a side in its own kind of conditions (Asia, or elsewhere) against one that is not; the same x spin", ""),
    "bat_role": ("batter's place in the order over his last ten innings (seven roles)", "**what a man starts from** before his own record counts"),
    "bat_exp_all": ("his experience in the format", ""),
    "bat_exp": ("experience x role", ""),
    "bat_age": ("his age", ""),
    "bat_team": ("his side", ""),
    "bat_tier": ("a side outside the ten that have always played Tests", "their men start from each other's average, not from the ten's"),
    "bat_xf": ("his record in the other format, by balls", ""),
    "bat_dom": ("his runs and dismissals in other cricket against men of his kind", "first-class, one-day and T20 records"),
    "bat": ("**the batter**", "his own level on every outcome"),
    "bat_pp": ("batter x {early}", ""),
    "bat_death": ("batter x {late_phase}", ""),
    "bat_spin": ("batter x spin", ""),
    "bat_early": ("batter x his first {early_bf} balls", ""),
    "bat_away": ("batter away from home", ""),
    "bat_type": ("batter x six bowling types", ""),
    "bowl_role": ("bowler: pace or spin x part-time, regular, front-line", ""),
    "bowl_exp_all": ("his experience in the format", ""),
    "bowl_exp": ("experience x role", ""),
    "bowl_age": ("his age x pace or spin", ""),
    "bowl_team": ("his side", ""),
    "bowl_tier": ("a side outside the ten that have always played Tests", ""),
    "bowl_new": ("a bowler still new to the format (two spans of experience)", "what new men share, which an unrated man starts from"),
    "bowl_xf": ("his record in the other format, by balls", ""),
    "bowl_dom": ("his runs and wickets in other cricket against men of his kind", ""),
    "bowl": ("**the bowler**", "his own level on every outcome"),
    "bowl_pp": ("bowler x {early}", ""),
    "bowl_death": ("bowler x {late_phase}", ""),
    "bowl_lhb": ("bowler x left-handed batter", ""),
    "bowl_away": ("bowler away from home", ""),
}
NAMES = [c for c in CLASSES if c != "r0"]     # the outcomes in the order of a covariance (as in priors.py, which needs numba)
NOTHING = 0.0055     # a part whose spread is below this on wickets, fours and sixes moves no delivery


def spread(pri, part):
    """(wicket, four, six) standard deviations of a sized part, or None."""
    c = pri.get(part)
    return None if c is None else tuple(float(np.sqrt(np.asarray(c, float)[NAMES.index(k), NAMES.index(k)])) for k in ("wicket", "r4", "r6"))


def term_rows(blocks, pri, words):
    """(rows of the table of terms, names of the parts the data gave nothing to), in the order of TERMS."""
    rows, nothing = [], []
    for b, (what, why) in TERMS.items():
        if b not in blocks:
            continue
        what = what.format(**words)
        s, w = spread(pri, "ridge_" + b), spread(pri, "walk_" + b)
        if s is not None and max(s) < NOTHING and (w is None or max(w) < NOTHING):
            nothing.append(what.replace("**", ""))
            continue
        show = lambda i: "" if s is None else f"{s[i]:.2f}" + (f", a year {w[i]:.2f}" if w is not None else "")
        rows.append((what, why, show(0), show(1), show(2)))
    return rows, nothing


SWING_NAMES = {"re_match": ("the match", "both sides: pitch, ball, weather"), "re_fmatch": ("a match of a franchise league", "both sides"), "re_side": ("a side in the match", "both its innings"),
               "re_finn": ("an innings of a franchise league", "all of it"),
               "re_inn": ("the innings", "all of it"), "re_late": ("a third or fourth innings", "all of it, in place of the one above"),
               "re_stage": ("a stage of the innings", "every {stage} overs"), "re_lstage": ("a stage of a third or fourth innings", "every {stage} overs"),
               "re_short": ("a short stage", "every {short} overs"), "re_bat": ("the batter's day", "his innings"),
               "re_bowl": ("the bowler's day", "his bowling in an innings"), "re_spell": ("a spell", "until he has rested more than three overs")}


def swing_rows(pri, lam):
    """The table of swings a fit has: who swings, how long it lasts, and the standard deviations on wicket, four and six."""
    out = []
    for b, (who, how) in SWING_NAMES.items():
        s = spread(pri, "ridge_" + b)
        if s is not None:
            out.append((who, how.format(stage=int(lam.get("stage_overs", 0)), short=int(lam.get("short_overs", 0))), *(f"{x:.2f}" for x in s)))
    return out
