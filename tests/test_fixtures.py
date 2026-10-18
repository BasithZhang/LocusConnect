"""Engineering validation of preregistered inputs, not executed study results."""

from copy import deepcopy
from hashlib import sha256
import json
from math import hypot
import random

import pytest

from backend.fixtures import CATALOG_PATH, CASE_IDS, load_fixtures, observations
from backend.model import IDS, analyze


@pytest.fixture(scope="module")
def fixtures():
    return load_fixtures()


def by_id(fixtures, identity):
    return next(case for case in fixtures["cases"] if case["case_id"] == identity)


def test_catalog_bytes_are_preserved_and_twenty_complete_cases_are_defined(fixtures):
    assert sha256(CATALOG_PATH.read_bytes()).hexdigest() == (
        "c30365cd5064ce1845329fd41df58b8b82d1213d9c302d37f90bfb86f548e5ad")
    assert [case["case_id"] for case in fixtures["cases"]] == list(CASE_IDS)
    assert sum(case["reference_class"] == "Normal" for case in fixtures["cases"]) == 10
    assert sum(case["reference_class"] == "Congested" for case in fixtures["cases"]) == 10
    for case in fixtures["cases"]:
        assert case["threshold"] == 0.1
        assert case["observation_frame_id"] == 8
        assert [frame["frame_id"] for frame in case["frames"]] == list(range(9))
        assert [frame["elapsed"] for frame in case["frames"]] == [number / 2 for number in range(9)]
        for frame in case["frames"]:
            assert [point["id"] for point in frame["ground_truth"]] == list(IDS)
            assert sum(frame["reference_occupancy"].values()) + frame["reference_outside"] == 5


@pytest.mark.parametrize("identity,counts,outside,reference_class", [
    ("N01", (2, 2, 1), 0, "Normal"), ("N02", (2, 2, 1), 0, "Normal"),
    ("N03", (1, 3, 1), 0, "Normal"), ("N04", (1, 3, 1), 0, "Normal"),
    ("N05", (2, 2, 1), 0, "Normal"), ("N06", (2, 2, 0), 1, "Normal"),
    ("N07", (1, 3, 0), 1, "Normal"), ("N08", (2, 2, 1), 0, "Normal"),
    ("N09", (2, 2, 1), 0, "Normal"), ("N10", (2, 2, 1), 0, "Normal"),
    ("C01", (3, 2, 0), 0, "Congested"), ("C02", (4, 1, 0), 0, "Congested"),
    ("C03", (5, 0, 0), 0, "Congested"), ("C04", (1, 1, 3), 0, "Congested"),
    ("C05", (2, 1, 2), 0, "Congested"), ("C06", (1, 4, 0), 0, "Congested"),
    ("C07", (1, 4, 0), 0, "Congested"), ("C08", (2, 1, 2), 0, "Congested"),
    ("C09", (3, 2, 0), 0, "Congested"), ("C10", (1, 1, 3), 0, "Congested"),
])
def test_independently_authored_final_reference_cases(fixtures, identity, counts, outside, reference_class):
    case = by_id(fixtures, identity)
    final = case["frames"][8]
    assert tuple(final["reference_occupancy"][zone] for zone in "ABC") == counts
    assert final["reference_outside"] == outside
    assert case["reference_class"] == reference_class


@pytest.mark.parametrize("identity,tag,axis,value,expected_zone", [
    ("N04", "tag_02", "x", 4, "B"),
    ("N05", "tag_05", "x", 10, "C"),
    ("N06", "tag_05", "x", 12, "outside"),
    ("N07", "tag_05", "y", 6, "outside"),
    ("C07", "tag_02", "x", 4, "B"),
    ("C08", "tag_04", "x", 10, "C"),
])
def test_exact_half_open_boundaries_are_executable(fixtures, identity, tag, axis, value, expected_zone):
    case = by_id(fixtures, identity)
    point = next(point for point in case["frames"][8]["ground_truth"] if point["id"] == tag)
    assert point[axis] == value
    fog = analyze(case["frames"][8]["ground_truth"], case["threshold"])
    assert next(point for point in fog["tags"] if point["id"] == tag)["zone"] == expected_zone
    if identity in ("C07", "C08"):
        assert case["frames"][7]["reference_occupancy"] != case["frames"][8]["reference_occupancy"]
        assert case["crossings"][0]["frame_id"] == case["crossings"][0]["window_end_frame_id"] == 8


def test_all_clean_crossings_and_windows_are_declared_and_paths_begin_normal(fixtures):
    expected = {
        "C01": ("A", 5, 7), "C02": ("A", 4, 6), "C03": ("A", 3, 5),
        "C04": ("C", 4, 6), "C05": ("C", 4, 6), "C06": ("B", 4, 6),
        "C07": ("B", 8, 8), "C08": ("C", 8, 8), "C09": ("A", 8, 8),
        "C10": ("C", 5, 7),
    }
    for case in fixtures["cases"]:
        assert analyze(case["frames"][0]["ground_truth"], 0.1)["exceeded"] == 0
        crossings = [(item["zone"], item["frame_id"], item["window_end_frame_id"])
                     for item in case["crossings"]]
        assert crossings == ([expected[case["case_id"]]] if case["case_id"] in expected else [])
        for left, right in zip(case["frames"], case["frames"][1:]):
            assert all(hypot(a["x"] - b["x"], a["y"] - b["y"]) <= 0.2
                       for a, b in zip(left["ground_truth"], right["ground_truth"]))
    assert sum(len(case["crossings"]) for case in fixtures["cases"]) == 10


def test_observations_are_reproducible_separate_copies_without_fabricated_timestamps(fixtures):
    original = deepcopy(fixtures)
    random_state = random.getstate()
    for case in fixtures["cases"]:
        produced = observations(case)
        assert produced == observations(case)
        assert len(produced) == 9
        for frame, source in zip(produced, case["frames"]):
            assert set(frame) == {"frame_id", "elapsed", "ground_truth", "observed", "delay_s"}
            assert frame["ground_truth"] == source["ground_truth"]
            assert frame["ground_truth"] is not source["ground_truth"]
            assert frame["observed"] is not frame["ground_truth"]
            assert all(left is not right for left, right in zip(frame["ground_truth"], frame["observed"]))
            if case["case_id"] not in ("N09", "C09"):
                assert frame["observed"] == frame["ground_truth"]
        produced[0]["observed"][0]["x"] = -999
        produced[0]["ground_truth"][0]["y"] = -999
        assert produced[1] == observations(case)[1]
    assert fixtures == original
    assert random.getstate() == random_state  # Seeded sources do not change global RNG state.


def test_fixed_noise_parameters_exercise_boundaries_without_clipping_or_reference_replacement(fixtures):
    for identity, seed in (("N09", 109), ("C09", 909)):
        case = by_id(fixtures, identity)
        assert case["noise"] == {"distribution": "gaussian", "std_m": 0.05, "seed": seed}
        produced = observations(case)
        assert all(point[axis] != clean[axis]
                   for frame in produced
                   for point, clean in zip(frame["observed"], frame["ground_truth"])
                   for axis in ("x", "y"))
        assert any(analyze(frame["observed"], 0.1)["tags"] != analyze(frame["ground_truth"], 0.1)["tags"]
                   for frame in produced)
        assert any([point["zone"] for point in analyze(frame["observed"], 0.1)["tags"]] !=
                   [point["zone"] for point in analyze(frame["ground_truth"], 0.1)["tags"]]
                   for frame in produced)
        # The clean references remain unchanged even when the measured fog differs.
        assert produced[8]["ground_truth"] == case["frames"][8]["ground_truth"]


def test_delay_parameters_are_seeded_bounded_and_cannot_reorder_two_hz_frames(fixtures):
    for case in fixtures["cases"]:
        produced = observations(case)
        delays = [frame["delay_s"] for frame in produced]
        if case["case_id"] in ("N10", "C10"):
            expected_seed = 110 if case["case_id"] == "N10" else 910
            assert case["delay"] == {"distribution": "uniform", "min_s": 0.1, "max_s": 0.35,
                                     "seed": expected_seed}
            assert all(0.1 <= value <= 0.35 for value in delays)
            assert len(set(delays)) == 9
        else:
            assert delays == [0.0] * 9
        arrivals = [frame["elapsed"] + frame["delay_s"] for frame in produced]
        assert arrivals == sorted(arrivals)


@pytest.mark.parametrize("corruption", [
    "schema", "case_order", "frame_time", "missing_tag", "nonfinite", "false_reference",
    "missing_crossing", "truncated_window", "initial_congested", "teleport", "noise", "delay",
])
def test_loader_rejects_corrupt_or_unregistered_inputs(fixtures, tmp_path, corruption):
    data = deepcopy(fixtures)
    if corruption == "schema":
        data["schema_version"] = True
    elif corruption == "case_order":
        data["cases"].reverse()
    elif corruption == "frame_time":
        data["cases"][0]["frames"][1]["elapsed"] = 0.6
    elif corruption == "missing_tag":
        data["cases"][0]["frames"][0]["ground_truth"].pop()
    elif corruption == "nonfinite":
        data["cases"][0]["frames"][0]["ground_truth"][0]["x"] = float("inf")
    elif corruption == "false_reference":
        data["cases"][0]["frames"][0]["reference_occupancy"] = {"A": 1, "B": 3, "C": 1}
    elif corruption == "missing_crossing":
        data["cases"][10]["crossings"] = []
    elif corruption == "truncated_window":
        data["cases"][10]["crossings"][0]["window_end_frame_id"] = 6
    elif corruption == "initial_congested":
        case = data["cases"][10]
        case["frames"][0]["ground_truth"] = deepcopy(case["frames"][8]["ground_truth"])
        case["frames"][0]["reference_occupancy"] = {"A": 3, "B": 2, "C": 0}
    elif corruption == "teleport":
        data["cases"][0]["frames"][1]["ground_truth"][0]["x"] = 3.8  # Same zone, implausible step.
    elif corruption == "noise":
        data["cases"][0]["noise"] = {"distribution": "gaussian", "std_m": 0.05, "seed": 123}
    else:
        data["cases"][9]["delay"]["max_s"] = 0.5
    path = tmp_path / "fixtures.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid evaluation fixtures"):
        load_fixtures(path)


def test_loader_rejects_catalog_disagreement_and_returns_fresh_data(fixtures, tmp_path):
    path = tmp_path / "catalog.csv"
    path.write_bytes(CATALOG_PATH.read_bytes().replace(b"Dispersed baseline", b"Altered baseline"))
    with pytest.raises(ValueError, match="catalog description"):
        load_fixtures(catalog_path=path)
    reread = load_fixtures()
    reread["cases"][0]["frames"][0]["ground_truth"][0]["x"] = -999
    assert load_fixtures() == fixtures
