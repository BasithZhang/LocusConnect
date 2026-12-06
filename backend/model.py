"""The sole production implementation of cell occupancy and the crowding rule.

The 12 m x 6 m lab is divided into square cells of side cell_m (default 1 m: 72 cells of 1 m2; also 0.5, 1.5 or 2 m).
A position (x, y) belongs to cell (floor(x / cell_m), floor(y / cell_m)); the cell id is those two indices, "ix,iy".
A cell's density is its people count / cell_m^2. A cell alerts when it holds at least `threshold` people; the default
threshold keeps 5 persons/m2 (5 people per 1 m2 cell, 20 per 2 m cell, ...). The Venue Simulation page applies the
same rule.
"""

from math import ceil, floor, isfinite
from numbers import Real


IDS = tuple(f"tag_{number:02d}" for number in range(1, 6))
ROOM_W, ROOM_H = 12, 6
CELL_M = 1                      # default cell side in metres (area 1 m2)
CELL_SIZES = (0.5, 1, 1.5, 2)   # sizes compared on the Experiments page
CELL_SIZE_RANGE = (0.25, 6.0)   # any cell side the user types, in metres (cells at the room edge may be cut short)
DENSITY_LIMIT = 5               # persons/m2 behind the default threshold
DEFAULT_THRESHOLD = 5           # persons/m2 (= people in a 1 m2 cell)
THRESHOLD_RANGE = (2, 20)


def valid_cell_size(value, low=CELL_SIZE_RANGE[0], high=CELL_SIZE_RANGE[1]):
    """A typed cell side in metres, rounded to 0.01 m; 1 stays an int so 1 m cell ids read as metres."""
    if not finite_number(value) or not low <= value <= high:
        raise ValueError(f"Cell size must be a number of metres from {low:g} to {high:g}.")
    value = round(float(value), 2)
    return 1 if value == 1 else value


def people_needed(threshold, area):
    """People a cell of this area must hold to reach the density threshold: ceil(threshold x area), at least 1.
    1 m cells: 5; 0.5 m: 2; 1.5 m: 12; 2 m: 20 (threshold 5 persons/m2)."""
    return max(1, ceil(threshold * area - 1e-9))


def default_threshold(cell_m=CELL_M):
    """People per cell that keeps DENSITY_LIMIT persons/m2: 0.5 m -> 2, 1 m -> 5, 1.5 m -> 11, 2 m -> 20."""
    return max(THRESHOLD_RANGE[0], min(THRESHOLD_RANGE[1], round(DENSITY_LIMIT * cell_m * cell_m)))


def ids_for(people):
    """Tag identities for a run with this many people (5 for the controlled study)."""
    return tuple(f"tag_{number:02d}" for number in range(1, people + 1))


def finite_number(value):
    """Reject booleans, strings, missing values and nonfinite coordinates."""
    if not isinstance(value, Real) or isinstance(value, bool):
        return False
    try:
        return isfinite(value)
    except OverflowError:
        return False


def cell_id(ix, iy):
    return f"{ix},{iy}"


def cell_at(x, y, cell_m=CELL_M):
    """'ix,iy' for a position in the room, 'outside' past an edge (x = 12 or y = 6 is outside), 'invalid' if unusable."""
    if not finite_number(x) or not finite_number(y):
        return "invalid"
    if x < 0 or x >= ROOM_W or y < 0 or y >= ROOM_H:
        return "outside"
    return cell_id(floor(x / cell_m), floor(y / cell_m))


def analyze(tags, threshold, ids=IDS, cell_m=CELL_M):
    """Validate the expected identities, preserve bad positions, and count people per cell (side cell_m).

    threshold is a density (persons/m2). A cell is exceeded when it holds at least people_needed(threshold, its area)
    people, i.e. its density reaches the threshold. Only occupied cells are listed (most people first)."""
    if not finite_number(threshold) or threshold < 1:
        raise ValueError("Threshold must be a finite number of people (at least 1).")
    if not isinstance(tags, (list, tuple)) or len(tags) != len(ids):
        raise ValueError("A frame requires exactly five distinct expected tag IDs." if ids == IDS
                         else f"A frame requires exactly {len(ids)} distinct expected tag IDs.")
    if any(not isinstance(tag, dict) for tag in tags):
        raise ValueError("Each tag must be an object with an expected ID.")
    identities = [tag.get("id") for tag in tags]
    if any(not isinstance(identity, str) for identity in identities) or set(identities) != set(ids):
        raise ValueError("A frame requires exactly five distinct expected tag IDs." if ids == IDS
                         else f"A frame requires exactly {len(ids)} distinct expected tag IDs.")

    points, counts = [], {}
    for tag in tags:
        x, y = tag.get("x"), tag.get("y")
        cell = cell_at(x, y, cell_m)
        points.append({"id": tag["id"], "x": x if finite_number(x) else None,
                       "y": y if finite_number(y) else None, "cell": cell})
        if cell not in ("outside", "invalid"):
            counts[cell] = counts.get(cell, 0) + 1
    cells = []
    for identity, occupancy in counts.items():
        ix, iy = (int(v) for v in identity.split(","))
        # a cell at the far wall may be cut short when the size does not divide the room: use its real area
        area = min(cell_m, ROOM_W - ix * cell_m) * min(cell_m, ROOM_H - iy * cell_m)
        cells.append({"id": identity, "x": ix, "y": iy, "size": cell_m, "occupancy": occupancy,
                      "area": round(area, 4), "density": occupancy / area, "threshold": threshold,
                      "needed": people_needed(threshold, area),
                      "exceeded": occupancy >= people_needed(threshold, area)})
    cells.sort(key=lambda c: (-c["occupancy"], c["y"], c["x"]))
    peak = cells[0] if cells else None
    return {
        "tags": points,
        "cells": cells,
        "tracked_count": len(points),
        "assigned_count": sum(counts.values()),
        "outside": sum(point["cell"] == "outside" for point in points),
        "invalid": sum(point["cell"] == "invalid" for point in points),
        "peak": peak["occupancy"] if peak else 0,
        "peak_cell": peak["id"] if peak else None,
        "exceeded": sum(c["exceeded"] for c in cells),
    }


def exceeded_ids(state):
    return {c["id"] for c in state["cells"] if c["exceeded"]}
