import importlib.util
import json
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
    assert (a.seeds, a.minutes, a.sizes, a.out, a.readme) == (1, 2.0, [20, 40, 60], None, None)
    a = m.parse_args([])
    assert (a.seeds, a.minutes) == (5, 10.0) and a.out.name == "density_methods.json" and a.readme.name == "README.md"


def test_fresh_fixes(m):
    latest = {"A": (1.0, 1.0, 8.8, 8.9), "B": (2.0, 2.0, 8.9, 9.0)}
    assert m.fresh_fixes(latest, 10.0) == [(2.0, 2.0)]


def _scores(f1, **kw):
    base = {k: 1.0 for k in ("precision", "recall", "false_alarms_per_min", "delay_median_s", "delay_p95_s",
                             "density_mae", "flicker_per_min", "cost_median_ms", "cost_p95_ms")}
    base.update(kw)
    base["f1"] = f1
    return base


def test_aggregate_and_robustness(m):
    per_seed = [{"on": {"grid": _scores(0.5)}, "off": {"grid": _scores(1.0)}},
                {"on": {"grid": _scores(0.7)}, "off": {"grid": _scores(1.0)}}]
    agg = m.aggregate(per_seed)["grid"]
    assert agg["robustness"]["mean"] == pytest.approx(0.6)
    assert agg["on"]["f1"]["mean"] == pytest.approx(0.6) and agg["on"]["f1"]["sd"] == pytest.approx(0.1414, abs=1e-4)
    assert agg["off"]["f1"] == {"mean": 1.0, "sd": 0.0, "n": 2}


def _report(m, f1_on, robust=None):
    """A synthetic report: one size (60), every method with the given F1 On (dict) and F1 Off 0.8."""
    ms = lambda v: {"mean": v, "sd": 0.0 if v is not None else None, "n": 1 if v is not None else 0}  # noqa: E731
    results = {}
    for meth in m.ALL_METHODS:
        on = {k: ms(1.0) for k in m.SCORES}
        on["f1"] = ms(f1_on.get(meth, 0.3))
        off = {k: ms(1.0) for k in m.SCORES}
        off["f1"] = ms(0.8)
        results[meth] = {"60": {"on": on, "off": off, "robustness": ms((robust or {}).get(meth, 0.9))}}
    return {"config": {"sizes": [60], "seeds": 1, "minutes": 2.0, "threshold": 2.0}, "results": results}


def test_best_and_verdict_wording(m):
    rep = _report(m, {"knn": 0.8, "kde": 0.78, "grid": 0.5, "voronoi": None}, robust={"grid": 0.5})
    assert m.best(rep)["method"] == "knn"
    for meth in m.ALL_METHODS:
        v = m.verdict(meth, rep)
        assert "on these simulated runs" in v and v.startswith(m.LABELS[meth] + ":")
    assert "best on these simulated runs" in m.verdict("knn", rep)
    assert "about as good as the best" in m.verdict("kde", rep)
    assert "behind the best" in m.verdict("dbscan", rep)
    assert "no reference crowding" in m.verdict("voronoi", rep)
    assert "UWB noise" in m.verdict("grid", rep) and "loses more than 20 %" in m.verdict("grid", rep)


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
    text = readme.read_text(encoding="utf-8")
    assert m.MARK_START in text and m.MARK_END in text
    assert all(label in text for label in m.LABELS.values())


def test_committed_results_are_complete_and_match_readme(m):
    # the m fixture skips without jupedsim (the script imports the simulator)
    rep = json.loads((ROOT / "evaluation" / "density_methods.json").read_text(encoding="utf-8"))
    c = rep["config"]
    assert (c["sizes"], c["seeds"], c["minutes"], c["quick"]) == ([20, 40, 60], 5, 10.0, False)
    for meth in m.ALL_METHODS:
        for size in ("20", "40", "60"):
            r = rep["results"][meth][size]
            assert set(r["on"]) == set(r["off"]) == set(m.SCORES) and "robustness" in r
        assert "on these simulated runs" in rep["verdicts"][meth]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    inside = readme.split(m.MARK_START)[1].split(m.MARK_END)[0]
    assert inside.strip() == m.readme_block(rep).strip()
