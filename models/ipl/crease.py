"""Who is in with whom in the lower order. Needs only numpy, so that the simulator's Python twin can use it where the fits' numba is missing."""
# %% imports
import numpy as np

PAIR = ["recognised", "eight", "nine", "ten", "eleven"]
FARM = ["better_with_ten", "better_with_eight", "ten_with_better", "eight_with_better"]


# %% rows of the blocks `pair` and `farm`


def pair_group(role):
    """A batting role's place in PAIR (roles from 0, the opener, to 6, the eleven)."""
    return np.maximum(np.asarray(role).astype(np.int64) - 2, 0)


def pair_rows(striker, partner, had):
    """Rows of the blocks pair and farm for two men's groups and the legal balls the over has had, -1 where neither is in the lower order
    (farm: or where they are of a kind). The better man looks for the strike late in the over, his partner is left to hold it."""
    kind = np.select([(striker < partner) & (partner >= 3), striker < partner, (striker > partner) & (striker >= 3), striker > partner], [0, 1, 2, 3], -1)
    return np.where(striker + partner > 0, striker * len(PAIR) + partner, -1), np.where(kind >= 0, kind * 6 + had, -1)
