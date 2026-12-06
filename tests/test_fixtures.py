"""Engineering validation of preregistered inputs, not executed study results."""

from copy import deepcopy
import csv
from hashlib import sha256
import json
from math import floor, hypot
import random

import pytest

from backend.fixtures import CATALOG_PATH, CASE_IDS, load_fixtures, observations
from backend.model import IDS, analyze


@pytest.fixture(scope="module")
def fixtures():
    return load_fixtures()


def by_id(fixtures, identity):
    return next(case for case in fixtures["cases"] if case["case_id"] == identity)


def floor_cells(points):
    """Reference counts by plain floor() arithmetic, independent of backend/model.py."""
    cells, outside = {}, 0
    for p in points:
        if 0 <= p["x"] < 12 and 0 <= p["y"] < 6:
            key = f"{floor(p['x'])},{floor(p['y'])}"
            cells[key] = cells.get(key, 0) + 1
        else:
            outside += 1
    return cells, outside


def test_catalog_bytes_are_preserved_and_twenty_complete_cases_are_defined(fixtures):
    assert sha256(CATALOG_PATH.read_bytes()).hexdigest() == (
        "7a35ac59ba5c08f7117600a386a2b73dc5fe41f42ffea5ad5f50f6703c2b29c4")
    with CATALOG_PATH.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert list(rows[0]) == ["case_id", "planned_condition", "clean_fullest_cell", "clean_fullest_count",
                             "clean_outside", "threshold_people_per_cell", "comparison", "planned_reference_class",
                             "variant", "execution_status", "observed_class", "observed_fullest_cell",
                             "observed_fullest_count", "count_error", "alert_response_seconds", "result"]
    assert fixtures["schema_version"] == 2 and fixtures["cell_m"] == 1 and fixtures["sample_interval_s"] == 0.5
    assert [case["case_id"] for case in fixtures["cases"]] == list(CASE_IDS)
    assert sum(case["reference_class"] == "Normal" for case in fixtures["cases"]) == 10
    assert sum(case["reference_class"] == "Congested" for case in fixtures["cases"]) == 10
    for case, row in zip(fixtures["cases"], rows):
        assert case["threshold"] == 5 and type(case["threshold"]) is int
        assert row["threshold_people_per_cell"] == "5" and row["comparison"] == "count >= threshold; 1 m x 1 m cells"
        assert case["observation_frame_id"] == 8
        assert [frame["frame_id"] for frame in case["frames"]] == list(range(9))
        assert [frame["elapsed"] for frame in case["frames"]] == [number / 2 for number in range(9)]
        for frame in case["frames"]:
            assert [point["id"] for point in frame["ground_truth"]] == list(IDS)
            assert sum(frame["reference_cells"].values()) + frame["reference_outside"] == 5
            assert (frame["reference_cells"], frame["reference_outside"]) == floor_cells(frame["ground_truth"])
        final = case["frames"][8]["reference_cells"]
        fullest = min(final, key=lambda c: (-final[c], int(c.split(",")[1]), int(c.split(",")[0])))
        assert (row["clean_fullest_cell"], int(row["clean_fullest_count"])) == (fullest, final[fullest])
        assert int(row["clean_outside"]) == case["frames"][8]["reference_outside"]


@pytest.mark.parametrize("identity,cells,outside,reference_class", [
    ("N01", {"10,0": 1, "1,1": 1, "6,1": 1, "9,3": 1, "4,4": 1}, 0, "Normal"),
    ("N02", {"2,1": 1, "10,1": 1, "7,2": 1, "4,3": 1, "8,3": 1}, 0, "Normal"),
    ("N03", {"9,1": 1, "5,3": 4}, 0, "Normal"),
    ("N04", {"5,2": 4, "6,2": 1}, 0, "Normal"),
    ("N05", {"8,2": 4, "8,3": 1}, 0, "Normal"),
    ("N06", {"11,2": 4}, 1, "Normal"),
    ("N07", {"4,5": 4}, 1, "Normal"),
    ("N08", {"9,1": 1, "5,2": 4}, 0, "Normal"),
    ("N09", {"5,3": 4, "8,3": 1}, 0, "Normal"),
    ("N10", {"3,4": 1, "6,4": 4}, 0, "Normal"),
    ("C01", {"3,2": 5}, 0, "Congested"), ("C02", {"6,3": 5}, 0, "Congested"),
    ("C03", {"8,1": 5}, 0, "Congested"), ("C04", {"11,2": 5}, 0, "Congested"),
    ("C05", {"0,0": 5}, 0, "Congested"), ("C06", {"8,4": 5}, 0, "Congested"),
    ("C07", {"6,2": 5}, 0, "Congested"), ("C08", {"2,3": 5}, 0, "Congested"),
    ("C09", {"5,2": 5}, 0, "Congested"), ("C10", {"10,4": 5}, 0, "Congested"),
])
def test_independently_authored_final_reference_cases(fixtures, identity, cells, outside, reference_class):
    case = by_id(fixtures, identity)
    final = case["frames"][8]
    assert final["reference_cells"] == cells
    assert final["reference_outside"] == outside
    assert case["reference_class"] == reference_class
    # Normal cases peak one below the threshold or less; congested cases reach it exactly
    if reference_class == "Congested":
        assert max(cells.values()) == 5
    else:
        assert max(cells.values()) <= 4


@pytest.mark.parametrize("identity,tag,axis,value,expected_cell", [
    ("N04", "tag_05", "x", 6, "6,2"),
    ("N05", "tag_05", "y", 3, "8,3"),
    ("N06", "tag_05", "x", 12, "outside"),
    ("N07", "tag_05", "y", 6, "outside"),
    ("C07", "tag_05", "x", 6, "6,2"),
    ("C08", "tag_05", "y", 3, "2,3"),
])
def test_exact_half_open_boundaries_are_executable(fixtures, identity, tag, axis, value, expected_cell):
    case = by_id(fixtures, identity)
    point = next(point for point in case["frames"][8]["ground_truth"] if point["id"] == tag)
    assert point[axis] == value
    fog = analyze(case["frames"][8]["ground_truth"], case["threshold"])
    assert next(point for point in fog["tags"] if point["id"] == tag)["cell"] == expected_cell
    if identity.startswith("N"):
        # the boundary person does not join the four: no cell reaches 5
        assert fog["exceeded"] == 0 and fog["peak"] == 4
    else:
        # the boundary step itself completes the cell, on the crossing frame
        crossing = case["crossings"][0]
        assert crossing["cell"] == expected_cell and crossing["frame_id"] == 6
        before, on = case["frames"][5], case["frames"][6]
        assert before["reference_cells"] != on["reference_cells"] and on["reference_cells"] == {expected_cell: 5}
        assert next(p for p in on["ground_truth"] if p["id"] == tag)[axis] == value
        assert next(p for p in before["ground_truth"] if p["id"] == tag)[axis] < value


def test_all_clean_crossings_and_windows_are_declared_and_paths_begin_normal(fixtures):
    expected = {
        "C01": ("3,2", 6, 8), "C02": ("6,3", 6, 8), "C03": ("8,1", 2, 4),
        "C04": ("11,2", 7, 8), "C05": ("0,0", 6, 8), "C06": ("8,4", 6, 8),
        "C07": ("6,2", 6, 8), "C08": ("2,3", 6, 8), "C09": ("5,2", 4, 6),
        "C10": ("10,4", 4, 6),
    }
    for case in fixtures["cases"]:
        assert analyze(case["frames"][0]["ground_truth"], case["threshold"])["exceeded"] == 0
        crossings = [(item["cell"], item["frame_id"], item["window_end_frame_id"])
                     for item in case["crossings"]]
        assert crossings == ([expected[case["case_id"]]] if case["case_id"] in expected else [])
        for left, right in zip(case["frames"], case["frames"][1:]):
            # plausible continuous motion: at most 0.5 m per 0.5 s sample (1 m/s)
            assert all(hypot(a["x"] - b["x"], a["y"] - b["y"]) <= 0.5
                       for a, b in zip(left["ground_truth"], right["ground_truth"]))
        if case["case_id"] in expected:
            cell, onset, _ = expected[case["case_id"]]
            counts = [frame["reference_cells"].get(cell, 0) for frame in case["frames"]]
            assert all(n < 5 for n in counts[:onset]) and all(n == 5 for n in counts[onset:])   # stays congested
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


def test_fixed_noise_parameters_perturb_every_coordinate_without_clipping_or_reference_replacement(fixtures):
    for identity, seed in (("N09", 9109), ("C09", 9159)):
        case = by_id(fixtures, identity)
        assert case["noise"] == {"distribution": "gaussian", "std_m": 0.05, "seed": seed}
        produced = observations(case)
        assert all(point[axis] != clean[axis]
                   for frame in produced
                   for point, clean in zip(frame["observed"], frame["ground_truth"])
                   for axis in ("x", "y"))
        assert all(abs(point[axis] - clean[axis]) < 0.3            # 6 sigma: unclipped but bounded draws
                   for frame in produced
                   for point, clean in zip(frame["observed"], frame["ground_truth"])
                   for axis in ("x", "y"))
        assert any(analyze(frame["observed"], 5)["tags"] != analyze(frame["ground_truth"], 5)["tags"]
                   for frame in produced)
        # The clean references remain unchanged even when the measured fog differs.
        assert produced[8]["ground_truth"] == case["frames"][8]["ground_truth"]
    # C09 packs people 0.2 m from the cell edges, so the noise moves somebody across a cell boundary
    produced = observations(by_id(fixtures, "C09"))
    assert any([point["cell"] for point in analyze(frame["observed"], 5)["tags"]] !=
               [point["cell"] for point in analyze(frame["ground_truth"], 5)["tags"]]
               for frame in produced)


def test_delay_parameters_are_seeded_bounded_and_cannot_reorder_two_hz_frames(fixtures):
    for case in fixtures["cases"]:
        produced = observations(case)
        delays = [frame["delay_s"] for frame in produced]
        if case["case_id"] in ("N10", "C10"):
            expected_seed = 9210 if case["case_id"] == "N10" else 9260
            assert case["delay"] == {"distribution": "uniform", "min_s": 0.1, "max_s": 0.35,
                                     "seed": expected_seed}
            assert all(0.1 <= value <= 0.35 for value in delays)
            assert len(set(delays)) == 9
        else:
            assert delays == [0.0] * 9
        arrivals = [frame["elapsed"] + frame["delay_s"] for frame in produced]
        assert arrivals == sorted(arrivals)


@pytest.mark.parametrize("corruption", [
    "schema", "old_schema", "cell_size", "case_order", "frame_time", "missing_tag", "nonfinite", "false_reference",
    "zone_reference", "missing_crossing", "truncated_window", "wrong_crossing_cell", "initial_congested", "teleport",
    "float_threshold", "old_threshold", "noise", "delay",
])
def test_loader_rejects_corrupt_or_unregistered_inputs(fixtures, tmp_path, corruption):
    data = deepcopy(fixtures)
    if corruption == "schema":
        data["schema_version"] = True
    elif corruption == "old_schema":
        data["schema_version"] = 1
    elif corruption == "cell_size":
        data["cell_m"] = 2
    elif corruption == "case_order":
        data["cases"].reverse()
    elif corruption == "frame_time":
        data["cases"][0]["frames"][1]["elapsed"] = 0.6
    elif corruption == "missing_tag":
        data["cases"][0]["frames"][0]["ground_truth"].pop()
    elif corruption == "nonfinite":
        data["cases"][0]["frames"][0]["ground_truth"][0]["x"] = float("inf")
    elif corruption == "false_reference":
        data["cases"][0]["frames"][0]["reference_cells"] = {"10,0": 1, "1,1": 2, "9,3": 1, "4,4": 1}
    elif corruption == "zone_reference":
        frame = data["cases"][0]["frames"][0]
        frame["reference_occupancy"] = frame.pop("reference_cells")
    elif corruption == "missing_crossing":
        data["cases"][10]["crossings"] = []
    elif corruption == "truncated_window":
        data["cases"][10]["crossings"][0]["window_end_frame_id"] = 7
    elif corruption == "wrong_crossing_cell":
        data["cases"][10]["crossings"][0]["cell"] = "3,3"
    elif corruption == "initial_congested":
        case = data["cases"][10]
        case["frames"][0]["ground_truth"] = deepcopy(case["frames"][8]["ground_truth"])
        case["frames"][0]["reference_cells"] = {"3,2": 5}
    elif corruption == "teleport":
        point = data["cases"][0]["frames"][1]["ground_truth"][0]       # (1.5, 1.5) in cell 1,1
        point["x"], point["y"] = 1.9, 1.9                               # same cell, implausible 0.57 m step
    elif corruption == "float_threshold":
        data["cases"][0]["threshold"] = 5.0
    elif corruption == "old_threshold":
        data["cases"][0]["threshold"] = 0.1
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
    fullest = tmp_path / "fullest.csv"
    fullest.write_bytes(CATALOG_PATH.read_bytes().replace(b'C01,Convergence into one cell,"3,2",5',
                                                          b'C01,Convergence into one cell,"3,2",4'))
    assert fullest.read_bytes() != CATALOG_PATH.read_bytes()
    with pytest.raises(ValueError, match="fullest cell"):
        load_fixtures(catalog_path=fullest)
    reread = load_fixtures()
    reread["cases"][0]["frames"][0]["ground_truth"][0]["x"] = -999
    assert load_fixtures() == fixtures
