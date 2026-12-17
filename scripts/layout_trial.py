"""Simulate a layout headless and print its analysis metrics as JSON (backend/layout_trial.py).

    python scripts/layout_trial.py [--venue-dir DIR | --venue NAME] [--level crowded --max-people 100 | --people N]
                                   [--seconds 240] [--warmup 60] [--seeds 1 2] [--full]

One JSON line per seed (without the full analysis unless --full), then a "mean" line over the seeds.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.demo_venue import load_venue  # noqa: E402
from backend.layout_trial import people_for, trial  # noqa: E402

KEYS = ("bottleneck_s", "door_jam_s", "door_queue_avg", "door_queue_max", "stuck", "near_stuck", "crowded_s",
        "above2_s", "max_density")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--venue", default="classroom_9x7")
    ap.add_argument("--venue-dir", default=None)
    ap.add_argument("--level", default="crowded", choices=("quiet", "easy", "busy", "crowded"))
    ap.add_argument("--max-people", type=int, default=100)
    ap.add_argument("--people", type=int, default=None, help="the crowd target (overrides --level)")
    ap.add_argument("--seconds", type=float, default=240.0)
    ap.add_argument("--warmup", type=float, default=60.0)
    ap.add_argument("--seeds", type=int, nargs="+", default=[1])
    ap.add_argument("--full", action="store_true", help="include the whole analysis")
    args = ap.parse_args(argv)
    venue = load_venue(args.venue, folder=Path(args.venue_dir) if args.venue_dir else None)
    people = args.people if args.people is not None else people_for(args.level, args.max_people)
    runs = []
    for seed in args.seeds:
        r = trial(venue, seconds=args.seconds, people=people, seed=seed, warmup_s=args.warmup)
        if not args.full:
            r.pop("analysis")
        runs.append(r)
        print(json.dumps(r), flush=True)
    mean = {"people": people, "seeds": args.seeds,
            "held_mean": round(sum(r["held"]["mean"] for r in runs) / len(runs), 1),
            "short_mean": round(sum(r["short_mean"] for r in runs) / len(runs), 1),
            "wall_s": round(sum(r["wall_s"] for r in runs) / len(runs), 1)}
    for k in KEYS:
        vals = [r["metrics"][k] for r in runs if r["metrics"][k] is not None]
        mean[k] = round(sum(vals) / len(vals), 2) if vals else None
    print(json.dumps({"mean": mean}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
