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
