"""The sole production implementation of zone occupancy and density."""

from math import isfinite
from numbers import Real


IDS = tuple(f"tag_{number:02d}" for number in range(1, 6))
ZONES = (
    {"id": "A", "minX": 0, "maxX": 4, "area": 24, "width": 4},
    {"id": "B", "minX": 4, "maxX": 10, "area": 36, "width": 6},
    {"id": "C", "minX": 10, "maxX": 12, "area": 12, "width": 2},
)


def finite_number(value):
    """Reject booleans, strings, missing values and nonfinite coordinates."""
    if not isinstance(value, Real) or isinstance(value, bool):
        return False
    try:
        return isfinite(value)
    except OverflowError:
        return False


def zone_at(x, y):
    if not finite_number(x) or not finite_number(y):
        return "invalid"
    if x < 0 or x >= 12 or y < 0 or y >= 6:
        return "outside"
    return "A" if x < 4 else "B" if x < 10 else "C"


def analyze(tags, threshold):
    """Validate five identities, preserve bad positions, and classify full precision."""
    if not finite_number(threshold) or threshold < 0:
        raise ValueError("Threshold must be finite and non-negative.")
    if not isinstance(tags, (list, tuple)) or len(tags) != len(IDS):
        raise ValueError("A frame requires exactly five distinct expected tag IDs.")
    if any(not isinstance(tag, dict) for tag in tags):
        raise ValueError("Each tag must be an object with an expected ID.")
    identities = [tag.get("id") for tag in tags]
    if any(not isinstance(identity, str) for identity in identities) or set(identities) != set(IDS):
        raise ValueError("A frame requires exactly five distinct expected tag IDs.")

    points = []
    for tag in tags:
        x, y = tag.get("x"), tag.get("y")
        points.append({
            "id": tag["id"],
            "x": x if finite_number(x) else None,
            "y": y if finite_number(y) else None,
            "zone": zone_at(x, y),
        })
    zones = []
    for definition in ZONES:
        occupancy = sum(point["zone"] == definition["id"] for point in points)
        density = occupancy / definition["area"]
        zones.append({**definition, "occupancy": occupancy, "density": density,
                      "threshold": threshold, "exceeded": density > threshold})
    return {
        "tags": points,
        "zones": zones,
        "tracked_count": len(points),
        "assigned_count": sum(zone["occupancy"] for zone in zones),
        "outside": sum(point["zone"] == "outside" for point in points),
        "invalid": sum(point["zone"] == "invalid" for point in points),
        "peak": max(zone["density"] for zone in zones),
        "exceeded": sum(zone["exceeded"] for zone in zones),
    }
