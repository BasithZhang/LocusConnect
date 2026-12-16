"""dist/vendor/qrcode.js still produces the golden QR matrices (tests/qr_vectors.json).

Runs checks/verify-qr.py's comparison in headless Chromium; skips if Playwright or its Chromium is not available.
The golden matrices themselves are verified with an independent decoder by scripts/qr_decode_check.py (OpenCV).
"""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_check():
    spec = importlib.util.spec_from_file_location("verify_qr", ROOT / "checks" / "verify-qr.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def check():
    pytest.importorskip("playwright.sync_api")
    mod = _load_check()
    try:
        mod.encode_all([("x", {"ecl": "M"})])
    except Exception as error:  # no Chromium installed, sandbox refuses to launch, ...
        pytest.skip(f"Chromium cannot launch: {error}")
    return mod


def test_encoder_matches_golden_vectors(check):
    assert check.compare() == []


def test_comparison_catches_a_changed_module(check, tmp_path):
    golden = json.loads(check.VECTORS.read_text(encoding="utf-8"))
    row = golden[0]["rows"][10]
    golden[0]["rows"][10] = row[:12] + ("0" if row[12] == "1" else "1") + row[13:]
    path = tmp_path / "vectors.json"
    path.write_text(json.dumps(golden), encoding="utf-8")
    problems = check.compare(path)
    assert len(problems) == 1 and "matrix differs (1 modules)" in problems[0]
