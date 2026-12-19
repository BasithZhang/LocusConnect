import importlib.util
import json
import math
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _mod():
    spec = importlib.util.spec_from_file_location("density_compare", ROOT / "scripts" / "density_compare.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def m():
    pytest.importorskip("jupedsim")
    return _mod()


def test_quick_defaults(m):
    a = m.parse_args(["--quick"])
    assert (a.seeds, a.minutes, a.sizes, a.out, a.readme) == (1, 2.0, [20, 40, 60, 75], None, None)
    assert a.first_seed == 11                     # held-out: the tuning used seeds 1-3
    a = m.parse_args([])
    assert (a.seeds, a.minutes) == (5, 10.0) and a.out.name == "density_methods.json" and a.readme.name == "README.md"


def test_fresh_fixes(m):
    latest = {"A": (1.0, 1.0, 8.8, 8.9), "B": (2.0, 2.0, 8.9, 9.0)}
    assert m.fresh_fixes(latest, 10.0) == [(2.0, 2.0)]


def _scores(time_f1, f1=None, **kw):
    base = {k: 1.0 for k in ("time_precision", "time_recall", "precision", "recall", "false_alarms_per_min",
                             "delay_median_s", "delay_p95_s", "density_mae", "flicker_per_min", "cost_median_ms",
                             "cost_p95_ms")}
    base.update(kw)
    base["time_f1"] = time_f1
    base["f1"] = time_f1 if f1 is None else f1
    return base


def test_aggregate_and_robustness(m):
    per_seed = [{"on": {"grid": _scores(0.5, f1=0.9)}, "off": {"grid": _scores(1.0, f1=0.6)}},
                {"on": {"grid": _scores(0.7, f1=0.9)}, "off": {"grid": _scores(1.0, f1=0.6)}}]
    agg = m.aggregate(per_seed)["grid"]
    assert agg["robustness"]["mean"] == pytest.approx(0.6)                  # time-F1 On / Off
    assert agg["robustness_per_alert"]["mean"] == pytest.approx(1.5)        # per-alert F1 On / Off
    assert agg["on"]["time_f1"]["mean"] == pytest.approx(0.6)
    assert agg["on"]["time_f1"]["sd"] == pytest.approx(0.1414, abs=1e-4)
    assert agg["off"]["time_f1"] == {"mean": 1.0, "sd": 0.0, "n": 2}
    assert "own_reference" not in agg


def test_aggregate_own_reference(m):
    own = lambda f1: {"threshold": 5.0, "reference_crowded_share": 0.1,  # noqa: E731
                      "on": {k: f1 for k in m.OWN_KEYS}, "off": {k: f1 / 2 for k in m.OWN_KEYS}}
    per_seed = [{"on": {"lab_grid": _scores(0.0)}, "off": {"lab_grid": _scores(0.0)},
                 "own_reference": {"lab_grid": own(0.4)}},
                {"on": {"lab_grid": _scores(0.0)}, "off": {"lab_grid": _scores(0.0)},
                 "own_reference": {"lab_grid": own(0.6)}}]
    o = m.aggregate(per_seed)["lab_grid"]["own_reference"]
    assert o["threshold"] == 5.0 and o["reference_crowded_share"]["mean"] == pytest.approx(0.1)
    assert o["on"]["time_f1"]["mean"] == pytest.approx(0.5) and o["off"]["time_f1"]["mean"] == pytest.approx(0.25)


def _report(m, f1_on, off=None, per_alert=None):
    """A synthetic report: one size (60), every method with the given time-F1 On (dict) and time-F1 Off (dict,
    default 0.8); per-alert F1 from `per_alert` (default 0.5); Lab grid with its own-reference scores."""
    ms = lambda v: {"mean": v, "sd": 0.0 if v is not None else None, "n": 1 if v is not None else 0}  # noqa: E731
    results = {}
    for meth in m.ALL_METHODS:
        on = {k: ms(1.0) for k in m.SCORES}
        on["time_f1"] = ms(f1_on.get(meth, 0.3))
        off_ = {k: ms(1.0) for k in m.SCORES}
        off_["time_f1"] = ms((off or {}).get(meth, 0.8))
        on["f1"] = off_["f1"] = ms((per_alert or {}).get(meth, 0.5))
        results[meth] = {"60": {"on": on, "off": off_, "robustness": ms(0.9)}}
    results["lab_grid"]["60"]["own_reference"] = {
        "threshold": 5.0, "reference_crowded_share": ms(0.05),
        "on": {k: ms(0.4) for k in m.OWN_KEYS}, "off": {k: ms(0.6) for k in m.OWN_KEYS}}
    return {"config": {"sizes": [60], "seeds": 1, "minutes": 2.0, "threshold": 2.0}, "results": results,
            "reference_crowded_share": {"60": ms(0.88)}}


def test_best_ranks_on_time_f1_not_per_alert_f1(m):
    rep = _report(m, {"knn": 0.6, "grid_1m": 0.3}, per_alert={"grid_1m": 0.98, "knn": 0.7})
    assert m.best(rep)["method"] == "knn"
    assert "time-F1" in m.best(rep)["reason"]


def test_lab_grid_is_never_best_and_is_marked_not_comparable(m):
    rep = _report(m, {"lab_grid": 0.99, "knn": 0.6})
    assert m.best(rep)["method"] == "knn"
    v = m.verdict("lab_grid", rep)
    assert "not comparable at threshold 2" in v and "5 people/m² reference" in v
    assert "0.40 On, 0.60 Off" in v
    block = m.readme_block(rep)
    assert "not comparable (vs 5/m²: 0.40 / 0.60)" in block


def test_best_and_verdict_wording(m):
    rep = _report(m, {"knn": 0.8, "kde": 0.78, "grid": 0.5, "voronoi": None}, off={"grid": 0.7})
    assert m.best(rep)["method"] == "knn"
    for meth in m.ALL_METHODS:
        v = m.verdict(meth, rep)
        assert "on these simulated runs" in v and v.startswith(m.LABELS[meth] + ":")
        assert "time-F1" in v and "per-alert F1" in v
    assert "best on these simulated runs" in m.verdict("knn", rep)
    assert "about as good as the best" in m.verdict("kde", rep)
    assert "behind the best" in m.verdict("dbscan", rep)
    assert "no reference crowding" in m.verdict("voronoi", rep)
    assert "loses more than 20 %" in m.verdict("grid", rep)                 # 0.5 < 0.8 x 0.7


def test_noise_flags(m):
    # On more than 1.25 x Off: flagged as inflated by noise
    rep = _report(m, {"grid": 0.9, "knn": 0.62}, off={"grid": 0.1, "knn": 0.5})
    assert "scores higher with UWB noise On than Off" in m.verdict("grid", rep)
    assert "scores higher" not in m.verdict("knn", rep)                     # 0.62 < 1.25 x 0.5
    # the loss warning needs time-F1 Off of at least 0.1
    rep = _report(m, {"dbscan": 0.0, "kde": 0.05}, off={"dbscan": 0.04, "kde": 0.1})
    assert "loses more than 20 %" not in m.verdict("dbscan", rep)
    assert "loses more than 20 %" in m.verdict("kde", rep)


def test_readme_block_has_headline_and_notes(m):
    rep = _report(m, {"knn": 0.6})
    block = m.readme_block(rep)
    assert "Main score, time-F1" in block and "| *Reference crowded time* | 88 % |" in block
    assert "8 people/m²" in block and "thinner links" in block and "88 % of the time at 60 people" in block
    assert "Per-alert F1 (On / Off)" in block


def test_write_block_touches_only_the_block(m, tmp_path):
    readme = tmp_path / "README.md"
    readme.write_text("# Title\n\nbefore\n\n" + m.MARK_START + "\nold\n" + m.MARK_END + "\n\nafter\n", encoding="utf-8")
    m.write_block(readme, "new block")
    text = readme.read_text(encoding="utf-8")
    assert text == "# Title\n\nbefore\n\n" + m.MARK_START + "\nnew block\n" + m.MARK_END + "\n\nafter\n"
    m.write_block(readme, "new block")
    assert readme.read_text(encoding="utf-8") == text
    fresh = tmp_path / "R2.md"
    fresh.write_text("# T\n", encoding="utf-8")
    m.write_block(fresh, "b")
    m.write_block(fresh, "b")
    assert fresh.read_text(encoding="utf-8").count(m.MARK_START) == 1 and fresh.read_text(encoding="utf-8").startswith("# T\n")


def test_quick_run_writes_valid_json(m, tmp_path):
    out, readme = tmp_path / "d.json", tmp_path / "README.md"
    readme.write_text("# Title\n", encoding="utf-8")
    assert m.main(["--quick", "--sizes", "20", "--jobs", "1", "--out", str(out), "--readme", str(readme)]) == 0
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["config"]["quick"] is True and set(rep["results"]) == set(m.ALL_METHODS)
    for meth in m.ALL_METHODS:
        r = rep["results"][meth]["20"]
        for cond in ("on", "off"):
            assert set(r[cond]) == set(m.SCORES)
            assert all(set(v) == {"mean", "sd", "n"} for v in r[cond].values())
        assert set(r["robustness"]) == {"mean", "sd", "n"}
    assert set(rep["results"]["lab_grid"]["20"]["own_reference"]) == {"threshold", "reference_crowded_share", "on",
                                                                       "off"}
    assert set(rep["reference_crowded_share"]) == {"20"} and rep["notes"]
    assert set(rep["situations"]["20"]) == {"on", "off"} and set(rep["compute"]) == set(m.ALL_METHODS)
    text = readme.read_text(encoding="utf-8")
    assert m.MARK_START in text and m.MARK_END in text
    assert all(label in text for label in m.LABELS.values())


def test_committed_results_are_complete_and_match_readme(m):
    # the m fixture skips without jupedsim (the script imports the simulator)
    rep = json.loads((ROOT / "evaluation" / "density_methods.json").read_text(encoding="utf-8"))
    c = rep["config"]
    assert (c["sizes"], c["seeds"], c["minutes"], c["quick"]) == ([20, 40, 60, 75], 5, 10.0, False)
    for meth in m.ALL_METHODS:
        for size in ("20", "40", "60", "75"):
            r = rep["results"][meth][size]
            assert set(r["on"]) == set(r["off"]) == set(m.SCORES) and "robustness" in r
        assert "on these simulated runs" in rep["verdicts"][meth]
    assert rep["best"]["method"] not in m.OWN_REF and "time-F1" in rep["best"]["reason"]
    assert set(rep["reference_crowded_share"]) == set(rep["situations"]) == {"20", "40", "60", "75"}
    assert set(rep["compute"]) == set(m.ALL_METHODS) and rep["recommendation"]
    assert rep["recommendation"][0]["method"] == "knn"    # the best at 2 /m2; the Live demo's DBSCAN is the best at 5 /m2 (README)
    assert "not comparable at threshold 2" in rep["verdicts"]["lab_grid"]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    inside = readme.split(m.MARK_START)[1].split(m.MARK_END)[0]
    assert inside.strip() == m.readme_block(rep).strip()


def test_lab_grid_with_no_crowding_at_its_own_level(m):
    rep = _report(m, {"knn": 0.6})
    none = {"mean": None, "sd": None, "n": 0}
    own = rep["results"]["lab_grid"]["60"]["own_reference"]
    own["on"] = {k: none for k in m.OWN_KEYS}
    own["off"] = {k: none for k in m.OWN_KEYS}
    assert "never reach 5 people/m²" in m.verdict("lab_grid", rep)
    assert any("says nothing about the rule" in n for n in m.notes(rep))


def test_live_level_uses_the_live_reference_and_methods(m):
    """At 5 people/m2: 5 people in a 1 m2 circle, DBSCAN + Grid takes part; 2 is as before."""
    assert m.methods_at(2.0) == m.ALL_METHODS and m.ref_radius(2.0) == 1.0 and m.fixed_rule("lab_grid", 2.0)
    assert m.methods_at(5.0)[0] == "combined" and not {"lab_grid", "grid_1m"} & set(m.methods_at(5.0))     # Grid is that rule
    assert math.isclose(math.pi * m.ref_radius(5.0) ** 2, 1.0) and not m.fixed_rule("lab_grid", 5.0)
    five = [(3.0 + 0.2 * i, 1.5) for i in range(5)]
    run = {"frames": [{"t": k * 0.2, "truth": five, "on": five, "off": five} for k in range(50)]}
    out = m.assess(run, 5.0)
    assert out["reference_crowded_share"] > 0.7 and out["own_reference"] == {}
    assert out["on"]["combined"]["time_recall"] == 1.0
    assert m.assess(dict(run, frames=[dict(f, truth=five[:4], on=five[:4], off=five[:4]) for f in run["frames"]]), 5.0)["reference_episodes"] == 0


def test_committed_live_level_report_is_complete(m):
    rep = json.loads((ROOT / "evaluation" / "density_methods_5.json").read_text(encoding="utf-8"))
    assert rep["config"]["threshold"] == 5 and rep["config"]["sizes"] == list(m.SIZES) and rep["config"]["seeds"] == m.SEEDS
    assert set(rep["results"]) == set(m.methods_at(5.0)) == set(rep["verdicts"])
    assert rep["notes"] == m.notes(rep) and rep["recommendation"] == m.recommendation(rep)
    assert len(rep["layouts"]["rows"]) == 8 and len(rep["durations"]["alerts"]) == 4 and rep["tuning"]["methods"]
