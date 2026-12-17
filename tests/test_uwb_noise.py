"""The LEAPS-calibrated UWB model (backend/uwb_model.LeapsUwbModel): noise On matches the recordings' statistics,
noise Off is the exact truth at a regular 10 Hz with nothing lost. Plus scripts/fit_uwb_noise.py on a synthetic CSV."""
import importlib.util
import math
from pathlib import Path

import pytest

from backend import track_stats as ts
from backend.uwb_model import LEAPS_MEASURED, LeapsNoise, LeapsUwbModel

ROOT = Path(__file__).resolve().parent.parent


def _fit_module():
    spec = importlib.util.spec_from_file_location("fit_uwb_noise", ROOT / "scripts" / "fit_uwb_noise.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


FIT = _fit_module()


def _run(model, seconds=600.0, seed=11):
    truth, got = [], []
    for t, x, y in FIT.walk(seconds, model.period, seed):
        t = round(t, 6)
        truth.append((t, x, y))
        got.append((model.measure("T", x, y, t, 0, z=1.1), (t, x, y)))
    return truth, got


def test_noise_on_matches_the_recordings():
    _, got = _run(LeapsUwbModel(seed=3))
    track = [(r.t_measured, r.x, r.y, r.z) for r, _ in got if r is not None]
    s = FIT.measure([track])
    m = LEAPS_MEASURED
    assert 7.0 <= s["hz"] <= 8.8                                       # about 8 of the nominal 10 Hz
    assert 0.5 * m["gaps_per_min"] <= s["gaps_per_min"] <= 1.6 * m["gaps_per_min"]
    assert s["jitter_median"] == pytest.approx(m["jitter_median"], rel=0.25)
    assert s["jitter_p95"] == pytest.approx(m["jitter_p95"], rel=0.3)
    assert s["outlier_share"] == pytest.approx(m["outlier_share"], rel=0.4)
    assert s["speed_p95"] == pytest.approx(m["speed_p95"], rel=0.3)
    assert 0.15 <= s["lag1"] <= 0.5                                    # the error is correlated, not white
    assert s["z_sd"] == pytest.approx(m["z_sd"], rel=0.15)


def test_noise_on_has_rare_outliers_of_half_a_metre_or_more():
    model = LeapsUwbModel(seed=4)
    _, got = _run(model, 300.0)
    errs = [math.hypot(r.x - x, r.y - y) for r, (_, x, y) in got if r is not None]
    big = [e for e in errs if e > 0.5]
    assert 0.03 <= len(big) / len(errs) <= 0.15
    assert max(errs) < 1.4


def test_noise_on_dropouts_and_bursts():
    _, got = _run(LeapsUwbModel(seed=5), 300.0)
    times = [t for r, (t, _, _) in got if r is not None]
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert any(g > 0.3 for g in gaps) and max(gaps) <= LeapsNoise.burst_max_s + 0.25
    assert sum(1 for r, _ in got if r is None) / len(got) > 0.1


def test_noise_off_is_exact_regular_and_complete():
    model = LeapsUwbModel(seed=6)
    model.exact = True
    _, got = _run(model, 120.0)
    assert all(r is not None for r, _ in got)
    assert all((r.x, r.y, r.t_measured, r.t_arrive, r.z) == (x, y, t, t, 1.1) for r, (t, x, y) in got)
    times = [r.t_measured for r, _ in got]
    assert all(abs((b - a) - 0.1) < 1e-6 for a, b in zip(times, times[1:]))   # a regular 10 Hz


def test_switching_noise_off_and_on_mid_run():
    model = LeapsUwbModel(seed=7)
    on = [model.measure("A", 1.0, 1.0, i * 0.1, 0) for i in range(100)]
    assert any(r is not None and (r.x, r.y) != (1.0, 1.0) for r in on)
    model.exact = True
    off = [model.measure("A", 1.0, 1.0, 10.0 + i * 0.1, 0) for i in range(100)]
    assert all(r is not None and (r.x, r.y) == (1.0, 1.0) for r in off)
    model.exact = False
    again = [model.measure("A", 1.0, 1.0, 20.0 + i * 0.1, 0) for i in range(100)]
    assert any(r is not None and (r.x, r.y) != (1.0, 1.0) for r in again)


def test_rate_limit_and_bodies_add_outliers():
    model = LeapsUwbModel(seed=8)
    model.exact = True
    assert model.measure("A", 1, 1, 5.0) is not None
    assert model.measure("A", 1, 1, 5.05) is None            # faster than 10 Hz
    assert model.measure("A", 1, 1, 5.1) is not None
    clear, crowded = LeapsUwbModel(seed=9), LeapsUwbModel(seed=9)
    big = lambda m, b: sum(1 for i in range(4000)                  # noqa: E731
                           if (r := m.measure("A", 0.0, 0.0, i * 0.1, b)) and math.hypot(r.x, r.y) > 0.5)
    assert big(crowded, 8) > 1.3 * big(clear, 0)


def test_track_stats_on_a_clean_regular_track():
    track = [(i * 0.1, 0.05 * i, 0.0, 1.0) for i in range(100)]
    s = ts.stats(track)
    assert s["hz"] == pytest.approx(10.0) and s["gaps"] == 0 and s["jitter_median"] < 1e-9 and s["outlier_share"] == 0


def test_fit_script_recovers_a_known_model(tmp_path, capsys):
    """A synthetic recording made by the model itself: the fit lands near the model's own statistics."""
    params = LeapsNoise()
    model = LeapsUwbModel(params=params, seed=21)
    lines = ["seq,received_at,network_id,tag_id,label,x,y,z,quality,hz,device_timestamp_us,topic"]
    for t, x, y in FIT.walk(240.0, model.period, 5):
        r = model.measure("dc17", x, y, round(t, 6), 0, z=-1.0)
        if r is not None:
            lines.append(f"{len(lines)},00:00:00.000,0fff,dc17,IDDC17,{r.x},{r.y},{r.z},11,10.0,"
                         f"{int(1_700_000_000_000_000 + r.t_measured * 1e6)},leaps/0fff/node/uplink/location/dc17")
    path = tmp_path / "leaps_tag_stream.csv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert FIT.main([str(path), "--seconds", "200", "--rounds", "1", "--json"]) == 0
    out = __import__("json").loads(capsys.readouterr().out)
    assert out["simulated"]["jitter_median"] == pytest.approx(out["real"]["jitter_median"], rel=0.3)
    assert out["params"]["p_drop"] == pytest.approx(params.p_drop, abs=0.03)


def test_uwb_rate_setting_scales_the_model():
    """20 Hz: twice the readings with the same per-reading outlier share; bursts keep their rate per minute."""
    slow, fast = LeapsUwbModel(seed=21), LeapsUwbModel(seed=21)
    fast.set_rate(20)
    assert fast.period == pytest.approx(0.05) and slow.period == pytest.approx(0.1)
    stats = {}
    for name, model in (("slow", slow), ("fast", fast)):
        _, got = _run(model, 600.0)
        ok = [(r, p) for r, p in got if r is not None]
        times = [p[0] for _, p in ok]
        gaps = [b - a for a, b in zip(times, times[1:])]
        stats[name] = {"hz": len(ok) / 600.0,
                       "out": sum(1 for r, (_, x, y) in ok if math.hypot(r.x - x, r.y - y) > 0.5) / len(ok),
                       "bursts": sum(1 for g in gaps if g > 0.3) / 10.0}
    assert stats["fast"]["hz"] == pytest.approx(2 * stats["slow"]["hz"], rel=0.1)
    assert stats["fast"]["out"] == pytest.approx(stats["slow"]["out"], rel=0.35)
    assert stats["fast"]["bursts"] == pytest.approx(stats["slow"]["bursts"], rel=0.4)
    for bad in (5, 15, True, "20"):
        with pytest.raises(ValueError):
            fast.set_rate(bad)


def test_noise_off_follows_the_exact_rate_when_set():
    """The live simulator sets exact_rate_hz to its 20 Hz step: noise Off is the exact truth every 0.05 s."""
    model = LeapsUwbModel(seed=22)
    model.exact, model.exact_rate_hz = True, 20.0
    got = [model.measure("A", 1.0, 2.0, round(i * 0.05, 6)) for i in range(100)]
    assert all(r is not None and (r.x, r.y, r.t_arrive) == (1.0, 2.0, r.t_measured) for r in got)
    model.exact = False                                  # noise On: back to the UWB rate (10 Hz)
    assert model.period == pytest.approx(0.1)
