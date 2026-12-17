import json, importlib.util
from pathlib import Path
import pytest
ROOT = Path(__file__).resolve().parent.parent

def _mod():
    spec = importlib.util.spec_from_file_location("crowd_realism", ROOT / "scripts" / "crowd_realism.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m

def _run(**kw):
    base = dict(overlaps=0, stuck=0, ms_per_step_mean=3.0, accel_p95=2.0, sharp_turns_per_min=1.0)
    return {**base, **kw}

def test_choose_model_prefers_smoothest_clean_model():
    m = pytest.importorskip("jupedsim") and _mod()
    runs = {"cfsm": _run(), "avm": _run(accel_p95=1.0), "sfm": _run(accel_p95=0.8, overlaps=2), "cfsm_v3": _run()}
    assert m.choose_model(runs)["chosen"] == "avm" and not m.choose_model(runs)["fallback"]

def test_choose_model_falls_back_to_cfsm():
    m = pytest.importorskip("jupedsim") and _mod()
    runs = {"cfsm": _run(), "avm": _run(accel_p95=2.5), "sfm": _run(accel_p95=0.5, stuck=1),
            "cfsm_v3": _run(accel_p95=1.0, ms_per_step_mean=20.0)}
    c = m.choose_model(runs)
    assert c["chosen"] == "cfsm" and c["fallback"] and "sfm" in c["reason"]

def test_choose_model_weighs_stuck_against_cfsm():
    """Ruling T9: stuck need not be 0, but a candidate may not be stuck more often than cfsm."""
    m = pytest.importorskip("jupedsim") and _mod()
    runs = {"cfsm": _run(stuck=50), "avm": _run(accel_p95=0.5, stuck=51), "sfm": _run(accel_p95=1.0, stuck=24),
            "cfsm_v3": _run(accel_p95=1.5, stuck=50)}
    c = m.choose_model(runs)
    assert c["chosen"] == "sfm" and not c["fallback"]
    runs["sfm"]["stuck"] = 60; runs["cfsm_v3"]["stuck"] = 60
    c = m.choose_model(runs)
    assert c["chosen"] == "cfsm" and c["fallback"] and "stuck 51 above cfsm 50" in c["reason"]


def test_choose_model_drops_excluded_models():
    m = pytest.importorskip("jupedsim") and _mod()
    runs = {"cfsm": _run(stuck=50), "avm": _run(accel_p95=1.5), "sfm": _run(accel_p95=0.5), "cfsm_v3": _run(overlaps=3)}
    assert m.choose_model(runs)["chosen"] == "sfm"
    c = m.choose_model(runs, {"sfm": "pushed"})
    assert c["chosen"] == "avm" and not c["fallback"]
    c = m.choose_model(runs, {"sfm": "pushed", "avm": "x"})
    assert c["chosen"] == "cfsm" and c["fallback"] and "sfm: excluded (pushed)" in c["reason"]


def test_stuck_criterion_is_improvement_over_old_crowd():
    m = pytest.importorskip("jupedsim") and _mod()
    old = {"accel_p95": 9.0, "stuck": 90}
    new = dict(speed_sd=0.2, accel_p95=3.0, overlaps=0, stuck=24, dwell_median=45, dwell_ks=0.1, ms_per_step_mean=10)
    assert m.criteria(new, old)["stuck"]
    assert not m.criteria({**new, "stuck": 90}, old)["stuck"]


def test_quick_run_writes_report_and_readme_block(tmp_path):
    m = pytest.importorskip("jupedsim") and _mod()
    readme = tmp_path / "README.md"; readme.write_text("# Title\n\nkeep me\n", encoding="utf-8")
    out = tmp_path / "r.json"
    assert m.main(["--quick", "--models", "classic,cfsm", "--out", str(out), "--readme", str(readme)]) == 0
    rep = json.loads(out.read_text())
    assert set(rep["runs"]) == {"classic", "cfsm"} and "speed_sd" in rep["runs"]["cfsm"]
    assert rep["model_choice"]["chosen"] == "cfsm"
    text = readme.read_text(encoding="utf-8")
    assert text.startswith("# Title\n\nkeep me\n") and text.count(m.MARK_START) == 1
    m.main(["--quick", "--models", "classic,cfsm", "--out", str(out), "--readme", str(readme)])
    assert readme.read_text(encoding="utf-8").count(m.MARK_START) == 1          # replaced, not appended twice


def test_default_model_is_the_recorded_choice_and_meets_the_spec():
    pytest.importorskip("jupedsim")
    from backend.live_crowd import DEFAULT_MODEL
    rep = json.loads((ROOT / "evaluation" / "crowd_realism.json").read_text())
    chosen = rep["model_choice"]["chosen"]
    assert DEFAULT_MODEL == chosen
    assert set(rep["runs"]) >= {"classic", "cfsm", "avm", "sfm", "cfsm_v3"}
    assert all(rep["criteria"][chosen].values()), rep["criteria"][chosen]
    assert rep["config"]["perf_people"] == 60 and rep["config"]["seeds"] >= 3


def test_from_json_rewrites_readme_without_benchmark(tmp_path):
    m = pytest.importorskip("jupedsim") and _mod()
    src = ROOT / "evaluation" / "crowd_realism.json"
    out, readme = tmp_path / "r.json", tmp_path / "README.md"
    readme.write_text(f"x\n{m.MARK_START}\nold\n{m.MARK_END}\ny\n", encoding="utf-8")
    assert m.main(["--from-json", str(src), "--out", str(out), "--readme", str(readme)]) == 0
    text = readme.read_text(encoding="utf-8")
    assert "not reached by any of the 4" in text and "40% of arrivals" in text and "opening-wave" in text
    assert "seed 24" in json.loads(out.read_text(encoding="utf-8"))["excluded"]["sfm"]
