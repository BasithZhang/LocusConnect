import math

import pytest

from backend.environment import RoomAir, air_band


def test_air_bands():
    assert air_band(799.9) == "OK"
    assert air_band(800) == "Stuffy"
    assert air_band(1400) == "Stuffy"
    assert air_band(1400.1) == "Poor"


def test_co2_steady_state_known_numbers():
    assert RoomAir(189).steady_state(25)[0] == pytest.approx(1245.397, abs=0.01)


def test_co2_after_one_hour():
    a = RoomAir(189)
    for _ in range(3600):
        a.step(25, 1.0)
    assert a.co2_ppm == pytest.approx(1204.30, abs=0.05)
    b = RoomAir(189)
    b.step(25, 3600.0)
    assert b.co2_ppm == pytest.approx(1204.30, abs=0.05)


def test_temperature_known_numbers():
    a = RoomAir(189)
    assert a.steady_state(25)[1] == pytest.approx(26.468, abs=0.002)
    a.step(25, 1200.0)
    assert a.temp_c == pytest.approx(25.560, abs=0.002)


def test_no_people_decays_to_outdoor_and_setpoint():
    a = RoomAir(189)
    a.co2_ppm, a.temp_c = 1500.0, 28.0
    for _ in range(6 * 60):
        a.step(0, 60.0)
    assert a.co2_ppm < 425 and a.temp_c < 24.01


def test_alert_hysteresis():
    a = RoomAir(189)
    a.co2_ppm = 1400.0
    a.step(0, 0.0)
    assert not a.alert
    a.co2_ppm = 1401.0
    a.step(0, 0.0)
    assert a.alert
    a.co2_ppm = 1350.0
    a.step(0, 0.0)
    assert a.alert
    a.co2_ppm = 1299.0
    a.step(0, 0.0)
    assert not a.alert


def test_set_ach_validation():
    a = RoomAir(189)
    for bad in (True, "3", float("nan"), 0.4, 12.5):
        with pytest.raises(ValueError, match="ventilation"):
            a.set_ach(bad)
    a.set_ach(6)
    assert a.ach == 6
    e6 = a.steady_state(25)[0] - 420
    a.set_ach(3)
    e3 = a.steady_state(25)[0] - 420
    assert e6 == pytest.approx(e3 / 2)


def test_assumptions_name_every_constant():
    text = " ".join(RoomAir(189).assumptions())
    for part in ("0.0052 L/s", "420 ppm", "189 m³", "3 air changes per hour", "75 W", "24 °C", "20 min", "estimated"):
        assert part in text, part


def test_as_dict_keys():
    d = RoomAir(189).as_dict()
    assert set(d) == {"co2_ppm", "temp_c", "air", "ach", "volume_m3", "height_m", "alert", "estimated"}
    assert d["estimated"] is True and d["co2_ppm"] == 420


def test_from_venue_volume():
    from backend.demo_venue import load_venue
    a = RoomAir.from_venue(load_venue())
    assert a.volume_m3 == pytest.approx(189.0) and a.as_dict()["height_m"] == 3.0
