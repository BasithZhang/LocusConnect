"""Skip marks for tests that need the git-ignored data/ folder."""

from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parents[1] / "data"


def needs_data(*paths):
    """Skip when any of `paths` (relative to data/) is missing."""
    missing = next((p for p in paths if not (DATA / p).exists()), None)
    reason = f"needs data/{missing} (the data folder is not in git; see README, Data)" if missing else ""
    return pytest.mark.skipif(missing is not None, reason=reason)
