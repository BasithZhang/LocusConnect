"""What the git-ignored data/ folder holds, so pages can say what is missing instead of failing."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"


def data_status(data_dir: Path | None = None) -> dict:
    """Counts of venue runs, insight runs, live runs and JuPedSim replays under data_dir (default DATA_DIR)."""
    base = Path(data_dir) if data_dir is not None else DATA_DIR
    status = {"present": base.is_dir(), "venue_runs": 0, "insight_runs": 0, "live_runs": 0, "jupedsim_replays": 0}
    if not status["present"]:
        return status
    venues = base / "venues"
    if venues.is_dir():
        for run in venues.iterdir():
            if not (run / "meta.json").is_file() or not (run / "map.json").is_file():
                continue
            status["venue_runs"] += 1
            status["insight_runs"] += (run / "insights.json").is_file()
            status["live_runs"] += (run / "live.json").is_file()
    replays = base / "jupedsim"
    if replays.is_dir():
        status["jupedsim_replays"] = sum(1 for p in replays.glob("*.json") if not p.name.endswith(".part.json"))
    return status
