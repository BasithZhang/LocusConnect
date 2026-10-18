"""Frozen controlled research inputs; the existing fog remains the classifier.

The fixture artifact contains authored clean references for every sampled frame.
Loading checks those references with ``model.analyze`` and the unchanged planned
catalog. Observations add only the declared seeded perturbations; the evaluation
runtime, rather than this module, supplies actual source/receipt timestamps.
"""

from copy import deepcopy
import csv
import json
from math import hypot, isclose
from pathlib import Path
from random import Random

from .model import IDS, ZONES, analyze, finite_number


ROOT = Path(__file__).resolve().parents[1]
FIXTURES_PATH = ROOT / "evaluation" / "fixtures.json"
CATALOG_PATH = ROOT / "evaluation" / "PLANNED_TEST_CATALOG.csv"
CASE_IDS = tuple(f"{prefix}{number:02d}" for prefix in ("N", "C") for number in range(1, 11))
ZONE_IDS = tuple(zone["id"] for zone in ZONES)


def _require(condition, message):
    if not condition:
        raise ValueError(f"Invalid evaluation fixtures: {message}")


def _integer(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _keys(value, keys, label):
    _require(isinstance(value, dict) and set(value) == set(keys), f"{label} fields")


def _validate_parameters(case):
    identity = case["case_id"]
    noise, delay = case["noise"], case["delay"]
    _keys(noise, ("distribution", "std_m", "seed"), f"{identity} noise")
    _keys(delay, ("distribution", "min_s", "max_s", "seed"), f"{identity} delay")
    _require(_integer(noise["seed"]) and _integer(delay["seed"]), f"{identity} integer seeds")
    _require(finite_number(noise["std_m"]), f"{identity} noise standard deviation")
    _require(all(finite_number(delay[key]) for key in ("min_s", "max_s")), f"{identity} delay bounds")
    noisy = identity in ("N09", "C09")
    delayed = identity in ("N10", "C10")
    _require(noise["distribution"] == ("gaussian" if noisy else "none"), f"{identity} noise variant")
    _require(noise["std_m"] == (0.05 if noisy else 0), f"{identity} noise standard deviation")
    _require(delay["distribution"] == ("uniform" if delayed else "none"), f"{identity} delay variant")
    _require(delay["min_s"] == (0.10 if delayed else 0), f"{identity} minimum delay")
    _require(delay["max_s"] == (0.35 if delayed else 0), f"{identity} maximum delay")


def load_fixtures(path=None, catalog_path=None):
    """Read and validate all 20 cases, without editing inputs or caching results.

    Optional paths support isolated engineering validation. Runtime callers use
    the repository's immutable artifact and original catalog through defaults.
    """
    with Path(path or FIXTURES_PATH).open(encoding="utf-8") as handle:
        data = json.load(handle)
    _keys(data, ("schema_version", "sample_interval_s", "cases"), "root")
    _require(_integer(data["schema_version"]) and data["schema_version"] == 1, "schema version")
    _require(finite_number(data["sample_interval_s"]) and data["sample_interval_s"] == 0.5,
             "2 Hz sample interval")
    _require(isinstance(data["cases"], list) and len(data["cases"]) == 20, "exactly 20 cases")
    _require(all(isinstance(case, dict) for case in data["cases"]), "case objects")
    _require(tuple(case.get("case_id") for case in data["cases"]) == CASE_IDS, "ordered case IDs")

    with Path(catalog_path or CATALOG_PATH).open(newline="", encoding="utf-8") as handle:
        catalog_rows = list(csv.DictReader(handle))
    _require(tuple(row.get("case_id") for row in catalog_rows) == CASE_IDS, "unchanged catalog IDs")

    for case, catalog in zip(data["cases"], catalog_rows):
        identity = case["case_id"]
        _keys(case, ("case_id", "description", "threshold", "reference_class", "observation_frame_id",
                     "noise", "delay", "frames", "crossings"), identity)
        _require(case["description"] == catalog["planned_condition"], f"{identity} catalog description")
        _require(finite_number(case["threshold"]) and case["threshold"] == 0.1
                 and case["threshold"] == float(catalog["threshold_participants_per_m2"]),
                 f"{identity} catalog threshold")
        _require(case["reference_class"] in ("Normal", "Congested")
                 and case["reference_class"] == catalog["planned_reference_class"],
                 f"{identity} catalog reference class")
        _require(_integer(case["observation_frame_id"]) and case["observation_frame_id"] == 8,
                 f"{identity} observation frame")
        _validate_parameters(case)
        _require(isinstance(case["frames"], list) and len(case["frames"]) == 9,
                 f"{identity} nine explicit frames")

        previous_points = None
        previous_exceeded = None
        expected_crossings = []
        for frame_id, frame in enumerate(case["frames"]):
            label = f"{identity} frame {frame_id}"
            _keys(frame, ("frame_id", "elapsed", "ground_truth", "reference_occupancy", "reference_outside"),
                  label)
            _require(_integer(frame["frame_id"]) and frame["frame_id"] == frame_id, f"{label} ID")
            _require(finite_number(frame["elapsed"]) and frame["elapsed"] == frame_id * 0.5,
                     f"{label} elapsed time")
            points = frame["ground_truth"]
            _require(isinstance(points, list) and len(points) == 5, f"{label} five explicit tags")
            for point in points:
                _keys(point, ("id", "x", "y"), f"{label} coordinate")
                _require(finite_number(point["x"]) and finite_number(point["y"]),
                         f"{label} finite clean coordinates")
                _require(0 <= point["x"] <= 12 and 0 <= point["y"] <= 6,
                         f"{label} room or exact room-edge coordinates")
            _require(tuple(point["id"] for point in points) == IDS, f"{label} ordered distinct identities")
            _keys(frame["reference_occupancy"], ZONE_IDS, f"{label} occupancy")
            _require(all(_integer(count) and 0 <= count <= 5
                         for count in frame["reference_occupancy"].values()), f"{label} integer counts")
            _require(_integer(frame["reference_outside"]) and 0 <= frame["reference_outside"] <= 5,
                     f"{label} integer outside count")
            _require(sum(frame["reference_occupancy"].values()) + frame["reference_outside"] == 5,
                     f"{label} tag conservation")

            # No alternate classifier: use exactly the production fog to check
            # separately authored expectations, never to create those references.
            result = analyze(points, case["threshold"])
            occupancy = {zone["id"]: zone["occupancy"] for zone in result["zones"]}
            _require(occupancy == frame["reference_occupancy"] and result["outside"] == frame["reference_outside"]
                     and result["invalid"] == 0, f"{label} clean reference disagrees with geometry")
            exceeded = {zone["id"] for zone in result["zones"] if zone["exceeded"]}
            if frame_id == 0:
                _require(not exceeded, f"{identity} must begin below threshold")
            if identity.startswith("N"):
                _require(not exceeded, f"{identity} normal clean trajectory")
            if previous_exceeded is not None:
                for zone in ZONE_IDS:
                    if zone in exceeded and zone not in previous_exceeded:
                        expected_crossings.append({"zone": zone, "frame_id": frame_id,
                                                   "window_end_frame_id": min(frame_id + 2, 8)})
            if previous_points is not None:
                _require(all(hypot(point["x"] - previous["x"], point["y"] - previous["y"]) <= 0.5
                             for point, previous in zip(points, previous_points)),
                         f"{label} plausible continuous motion (maximum 1 m/s)")
            previous_points, previous_exceeded = points, exceeded

        final = case["frames"][case["observation_frame_id"]]
        _require(final["reference_occupancy"] == {zone: int(catalog[f"clean_occupancy_{zone}"])
                                                  for zone in ZONE_IDS}
                 and final["reference_outside"] == int(catalog["clean_outside"]),
                 f"{identity} final catalog occupancy/outside")
        for zone in result["zones"]:
            _require(isclose(zone["density"], float(catalog[f'clean_density_{zone["id"]}']),
                             rel_tol=1e-14, abs_tol=1e-14), f"{identity} final catalog density")
        _require(("Congested" if result["exceeded"] else "Normal") == case["reference_class"],
                 f"{identity} final reference class")
        _require(isinstance(case["crossings"], list), f"{identity} crossing list")
        for crossing in case["crossings"]:
            _keys(crossing, ("zone", "frame_id", "window_end_frame_id"), f"{identity} crossing")
            _require(isinstance(crossing["zone"], str) and crossing["zone"] in ZONE_IDS
                     and _integer(crossing["frame_id"]) and _integer(crossing["window_end_frame_id"]),
                     f"{identity} crossing types")
        _require(case["crossings"] == expected_crossings, f"{identity} complete crossing windows")
    return data


def observations(case):
    """Produce independent, reproducible clean/observed copies and packet delays.

    Random draws are independent across coordinates, tags and sampled frames.
    Gaussian coordinates remain unclipped: out-of-room noisy observations must
    remain visible to the same fog classifier as every other observed packet.
    No timestamps are fabricated from the nominal elapsed or declared delay.
    """
    _validate_parameters(case)
    noise_rng, delay_rng = Random(case["noise"]["seed"]), Random(case["delay"]["seed"])
    output = []
    for frame in case["frames"]:
        clean = deepcopy(frame["ground_truth"])
        observed = deepcopy(clean)
        if case["noise"]["distribution"] == "gaussian":
            for point in observed:
                point["x"] += noise_rng.gauss(0, case["noise"]["std_m"])
                point["y"] += noise_rng.gauss(0, case["noise"]["std_m"])
        delay = (delay_rng.uniform(case["delay"]["min_s"], case["delay"]["max_s"])
                 if case["delay"]["distribution"] == "uniform" else 0.0)
        output.append({"frame_id": frame["frame_id"], "elapsed": frame["elapsed"],
                       "ground_truth": clean, "observed": observed, "delay_s": delay})
    return output
