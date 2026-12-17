"""Headless trials for suggested layouts: the fog node's child process (backend/layout_suggest_run.py).

    python scripts/layout_suggest.py JOB.json

JOB.json: {"runs": [{"key": "base", "folder": DIR}, {"key": "c1", "folder": DIR}, ...], "people": 75,
           "seconds": 120, "warmup": 45, "seeds": [1, 2], "density_every_s": 0.5}

Runs every layout once per seed, one after the other (one JuPedSim crowd at a time), and prints JSON lines:
  {"start": key, "seed": s, "i": i, "n": n}       a trial begins (i of n, from 0)
  {"progress": share}                              overall share done, about every simulated 10 s
  {"done": key, "seed": s, "held": {...}, "short_mean": x, "metrics": {...}, "doors": [...], "wall_s": w}
  {"error": key, "seed": s, "message": text}       a trial failed (the others still run)
  {"end": true}
Exits when its stdin closes (the fog node died), so it never outlives the fog node.
"""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.layout_trial import trial_folder  # noqa: E402

DOOR_KEYS = ("door", "name", "role", "in", "out", "queue_avg", "queue_max", "jam_s")


def say(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def watch_stdin() -> None:
    """The fog node holds our stdin open; when it goes away (EOF), stop at once."""
    def run():
        try:
            sys.stdin.read()
        except (OSError, ValueError):
            pass
        import os
        os._exit(3)
    threading.Thread(target=run, daemon=True).start()


def main(argv: list[str]) -> int:
    if "--exit-on-stdin-eof" in argv:
        argv = [a for a in argv if a != "--exit-on-stdin-eof"]
        # import JuPedSim (and everything it loads) first: on Windows a pending read on the stdin pipe blocks other
        # calls on that handle (GetFileType), and an import that asks about stdin would wait forever
        import backend.live_crowd  # noqa: F401
        watch_stdin()
    job = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    runs, seeds = job["runs"], list(job.get("seeds") or [1])
    plan = [(r, s) for r in runs for s in seeds]
    n = len(plan)
    for i, (run, seed) in enumerate(plan):
        say({"start": run["key"], "seed": seed, "i": i, "n": n})
        try:
            res = trial_folder(run["folder"], seconds=float(job.get("seconds", 120)), people=int(job["people"]),
                               seed=int(seed), warmup_s=float(job.get("warmup", 45)),
                               density_every_s=float(job.get("density_every_s", 0.5)),
                               progress=lambda f, i=i: say({"progress": round((i + f) / n, 4)}))
        except Exception as error:  # noqa: BLE001 - report and go on with the next trial
            say({"error": run["key"], "seed": seed, "message": f"{type(error).__name__}: {error}"})
            continue
        say({"done": run["key"], "seed": seed, "held": res["held"], "short_mean": res["short_mean"],
             "metrics": res["metrics"], "wall_s": res["wall_s"],
             "doors": [{k: d[k] for k in DOOR_KEYS if k in d} for d in res["doors"]]})
    say({"end": True})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
