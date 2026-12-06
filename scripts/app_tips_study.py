"""Does the Crowd Companion's crowd-aware advice lower crowding? (roadmap gate 2)

    <venue-sim>/.venv/Scripts/python.exe scripts/app_tips_study.py

The same campus festival (NYCU, 2,500 people, 24 stalls, show at 2:00, seed 1) simulated three times with venue-sim's
"advice" option (simulate.py): 0 %, 30 % and 60 % of the visitors use the app. App users who are about to walk to a
planned stall that holds more than 1 person/m2 go to the best quiet stall instead, and at the show they pick a spot with
fewer people around it. Everything else (arrivals, plans, the random seed) is identical.

Reads venue-sim/sim_out/nycu__tips_<share>/{positions,people}.csv (exact positions) and writes
evaluation/app_tips_study.json (GET /api/app-tips-study).
"""
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
SIM = Path(os.environ.get("LOCUSCONNECT_VENUE_SIM") or ROOT.parent / "Simulation" / "venue-sim") / "sim_out"
RUNS = [("nycu__tips_00", 0, "No app"), ("nycu__tips_30", 30, "30 % use the app"), ("nycu__tips_60", 60, "60 % use the app"),
        ("nycu__tips_60_space", 60, "60 %, space over view at the stage")]
SHOW_S = 120.0
BOOTH_BUSY = 15                      # people visiting one stall at once


def analyse(name, share, label):
    d = SIM / name
    pos = pd.read_csv(d / "positions.csv", usecols=["t", "person_id", "activity", "goal", "x", "y"])
    ppl = pd.read_csv(d / "people.csv")
    sc = json.loads((d / "scenario.json").read_text(encoding="utf-8")) if (d / "scenario.json").exists() else {}
    times = np.sort(pos["t"].unique())
    dt = float(times[1] - times[0])
    pos["cx"], pos["cy"] = np.floor(pos["x"]).astype(int), np.floor(pos["y"]).astype(int)
    cell = pos.groupby(["t", "cx", "cy"]).size().rename("n").reset_index()
    hot = cell[cell["n"] >= 5]
    per_t = hot.groupby("t").size().reindex(times, fill_value=0)
    in_hot = hot.groupby("t")["n"].sum().reindex(times, fill_value=0)       # people standing in crowded cells
    vis = pos[(pos["activity"] == "visiting") & pos["goal"].astype(str).str.startswith("booth")]
    booth_t = vis.groupby(["t", "goal"]).size()
    booth_peak = booth_t.groupby("goal").max()
    busy_booth_s = float((booth_t >= BOOTH_BUSY).sum() * dt)
    visits = ppl["visited"].fillna("").str.split(">").explode()
    visits = visits[visits.str.startswith("booth")]
    per_booth = visits.value_counts()
    show = times >= SHOW_S
    watch = pos[pos["activity"] == "watching"]
    wcell = watch.groupby(["t", "cx", "cy"]).size()
    gave_up = ppl["gave_up"].fillna("").str.len().gt(0).sum()
    every = max(1, int(round(5 / dt)))
    acts = ("watching", "walking", "wandering", "visiting", "crowding", "standing")
    for a in acts:
        pos[a] = (pos["activity"] == a).astype(np.int32)
    by = pos.groupby(["t", "cx", "cy"])[list(acts)].sum()
    hotc = by[by.sum(axis=1) >= 5]
    where = hotc.idxmax(axis=1).value_counts(normalize=True).round(3).to_dict()
    return {
        "run": name, "label": label, "share": share, "app_users_share": share / 100, "crowded_by_activity": where, "people": int(ppl.shape[0]),
        "advice": sc.get("advice"),
        "crowded_cells_peak": int(per_t.max()), "crowded_cells_mean": round(float(per_t.mean()), 1),
        "crowded_cell_minutes": round(float(per_t.sum() * dt / 60), 1),
        "crowded_cells_mean_show": round(float(per_t[show].mean()), 1),
        "crowded_cells_mean_before_show": round(float(per_t[~show].mean()), 1),
        "people_in_crowded_cells_mean": round(float(in_hot.mean()), 1),
        "people_in_crowded_cells_peak": int(in_hot.max()),
        "watchers_crowded_cells_mean": round(float((wcell >= 5).groupby("t").sum().reindex(times[show], fill_value=0).mean()), 1),
        "booth_visits": int(per_booth.sum()),
        "booth_visits_top_share": round(float(per_booth.max() / per_booth.sum()), 3) if len(per_booth) else None,
        "booth_visits_cv": round(float(per_booth.std() / per_booth.mean()), 3) if len(per_booth) else None,
        "busiest_booth_peak": int(booth_peak.max()) if len(booth_peak) else 0,
        "booth_busy_seconds": round(busy_booth_s, 1),
        "people_gave_up": int(gave_up),
        "series": {"t": [float(t) for t in times[::every]], "crowded_cells": [int(v) for v in per_t.values[::every]]},
    }


def main():
    rows = []
    for name, s, label in RUNS:
        if not (SIM / name / "positions.csv").exists():
            print(f"missing run {name}; simulate scenarios/{name}.json first")
            continue
        r = analyse(name, s, label)
        rows.append(r)
        print(f"{label}: crowded cells peak {r['crowded_cells_peak']}, mean {r['crowded_cells_mean']}, "
              f"during show {r['crowded_cells_mean_show']}, busiest stall {r['busiest_booth_peak']}, "
              f"stall-busy {r['booth_busy_seconds']} s, visits {r['booth_visits']} (cv {r['booth_visits_cv']})", flush=True)
    base = next((r for r in rows if r["run"] == "nycu__tips_00"), None)
    if base:
        for r in rows:
            r["vs_none"] = {k: (round(r[k] / base[k] - 1, 3) if base[k] else None) for k in
                            ("crowded_cells_peak", "crowded_cells_mean", "crowded_cell_minutes", "crowded_cells_mean_show",
                             "people_in_crowded_cells_mean", "busiest_booth_peak", "booth_busy_seconds",
                             "booth_visits", "booth_visits_cv", "watchers_crowded_cells_mean")}
    out = {"venue": "NYCU campus festival (Daxue Rd.)", "seed": 1, "show_s": SHOW_S, "booth_busy_people": BOOTH_BUSY,
           "rule": "App users skip a planned stall holding more than 1 person/m2 for the best quiet stall, and choose "
                   "show spots with fewer people around them. Exact simulated positions; crowded = a 1 m cell with 5+ people.",
           "runs": rows}
    path = ROOT / "evaluation" / "app_tips_study.json"
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print("wrote", path)


if __name__ == "__main__":
    sys.exit(main())
