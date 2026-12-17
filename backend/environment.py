"""Estimated room air: CO2 and temperature from the number of people. Pure Python (math and typing only).

There are no sensors: both values are ESTIMATES from occupancy, and every page labels them that way.

CO2, a well-mixed room:  dC/dt = (N*G*1e6 - Q*(C - C_out)) / V, with G in m3/s per person and Q in m3/s.
Temperature, first order: dT/dt = N*HEAT_W / C_eff - (T - T_SET_C) / TAU_S, with C_eff = 4 * rho*c_p(air) * V.
Both are stepped with the exact exponential solution for constant N over dt, so any dt is stable.
"""
from __future__ import annotations

import math
from typing import Literal

G_LPS = 0.0052            # CO2 breathed out per person, litres per second
C_OUT_PPM = 420.0         # outdoor CO2
ACH_DEFAULT = 3.0         # air changes per hour
ACH_RANGE = (0.5, 12.0)
HEAT_W = 75.0             # sensible heat per person
T_SET_C = 24.0            # where ventilation and the walls pull the room
TAU_S = 1200.0            # 20-minute time constant
AIR_RHO_CP = 1206.0       # J/(m3 K)
THERMAL_MASS_FACTOR = 4.0  # air plus furnishings
STUFFY_PPM = 800.0
HIGH_PPM = 1000.0
POOR_PPM = 1400.0
ALERT_CLEAR_PPM = 1300.0

_ACH_ERROR = "ventilation must be a number of air changes per hour from 0.5 to 12"


def air_band(co2_ppm: float) -> Literal["OK", "Stuffy", "Poor"]:
    if co2_ppm < STUFFY_PPM:
        return "OK"
    if co2_ppm <= POOR_PPM:
        return "Stuffy"
    return "Poor"


def _check_ach(ach) -> float:
    if isinstance(ach, bool) or not isinstance(ach, (int, float)) or not math.isfinite(ach):
        raise ValueError(_ACH_ERROR)
    if not ACH_RANGE[0] <= ach <= ACH_RANGE[1]:
        raise ValueError(_ACH_ERROR)
    return float(ach)


def _num(v: float) -> str:
    return f"{v:g}"


class RoomAir:
    def __init__(self, volume_m3: float, ach: float = ACH_DEFAULT, height_m: float = 3.0):
        self.volume_m3 = float(volume_m3)
        self.height_m = float(height_m)
        self.ach = _check_ach(ach)
        self.co2_ppm = C_OUT_PPM
        self.temp_c = T_SET_C
        self.alert = False

    @classmethod
    def from_venue(cls, venue, ach: float = ACH_DEFAULT) -> "RoomAir":
        h = float(getattr(venue, "height", 3.0))
        return cls(venue.width * venue.depth * h, ach, h)

    def set_ach(self, ach) -> None:
        self.ach = _check_ach(ach)

    def _q(self) -> float:
        return self.ach * self.volume_m3 / 3600.0   # m3/s

    def steady_state(self, people: int) -> tuple[float, float]:
        c_ss = C_OUT_PPM + people * G_LPS / 1000.0 * 1e6 / self._q()
        c_eff = THERMAL_MASS_FACTOR * AIR_RHO_CP * self.volume_m3
        t_ss = T_SET_C + people * HEAT_W * TAU_S / c_eff
        return c_ss, t_ss

    def step(self, people: int, dt: float) -> None:
        c_ss, t_ss = self.steady_state(people)
        dt = max(0.0, float(dt))
        self.co2_ppm = c_ss + (self.co2_ppm - c_ss) * math.exp(-self.ach / 3600.0 * dt)
        self.temp_c = t_ss + (self.temp_c - t_ss) * math.exp(-dt / TAU_S)
        if self.co2_ppm > POOR_PPM:
            self.alert = True
        elif self.co2_ppm < ALERT_CLEAR_PPM:
            self.alert = False

    def assumptions(self) -> list[str]:
        return [
            "These air values are estimated from the number of people in the room; nothing is measured.",
            f"Each person breathes out {_num(G_LPS)} L/s of CO₂; outdoor air holds {_num(C_OUT_PPM)} ppm.",
            f"The room holds {self.volume_m3:.0f} m³ of air ({_num(self.height_m)} m high), fully mixed.",
            f"Ventilation replaces the air {_num(self.ach)} air changes per hour.",
            f"Each person adds {_num(HEAT_W)} W of heat; ventilation and the walls pull the room toward "
            f"{_num(T_SET_C)} °C with a {TAU_S / 60:.0f} min time constant, and furniture stores "
            f"{_num(THERMAL_MASS_FACTOR)} times the heat of the air alone.",
            f"Air is OK below {_num(STUFFY_PPM)} ppm, Stuffy up to {_num(POOR_PPM)} ppm and Poor above.",
        ]

    def as_dict(self) -> dict:
        return {"co2_ppm": round(self.co2_ppm), "temp_c": round(self.temp_c, 1), "air": air_band(self.co2_ppm),
                "ach": self.ach, "volume_m3": round(self.volume_m3, 1), "height_m": self.height_m,
                "alert": self.alert, "estimated": True}
