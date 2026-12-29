"""The player table, cricketdata::player_meta (github.com/robjhyndman/cricketdata), by cricsheet id: birth date, country, playing role.

models/ipl/run_all.py fetches it. Until 28 December 2026 the IPL model looked for a CSV copy that no step of the build made, and went without
when it was not there: no ages, no word on a new man's role, and every uncapped overseas player counted as an Indian. So a missing table is
an error here."""
# %% imports
from functools import lru_cache

import pandas as pd

from models.intl.config import META_RDA


@lru_cache(maxsize=2)
def _read(path):
    import pyreadr
    return list(pyreadr.read_r(path).values())[0]


def table(path=None):
    """One row a man, with cricsheet_id, cricinfo_id, dob (a date), country, playing_role as text."""
    path = path or META_RDA
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing: python -m models.ipl.run_all fetch gets it")
    m = _read(str(path)).dropna(subset=["cricsheet_id"]).drop_duplicates("cricsheet_id")
    return m.assign(dob=pd.to_datetime(m["dob"], errors="coerce")).reset_index(drop=True)
