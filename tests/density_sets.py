"""Shared hand-built point sets for the density tests (import as `from density_sets import ...`)."""
from backend.demo_venue import load_venue
from backend.density_geom import Room

CLUSTER6 = [(6.6, 1.6), (6.75, 1.6), (6.9, 1.6), (6.6, 1.9), (6.75, 1.9), (6.9, 1.9)]  # centre (6.75, 1.75)
A = (6.6, 1.8)
B = (2.2, 5.0)


def lattice(c, n=4, step=0.4):
    """n x n points at `step` spacing centred at c, row by row from the corner (min x, min y)."""
    off = (n - 1) * step / 2
    return [(round(c[0] - off + i * step, 6), round(c[1] - off + j * step, 6)) for j in range(n) for i in range(n)]


LAT_A = lattice(A)
LAT_B = lattice(B)
TWO = LAT_A + LAT_B   # 32 people; TWO[0] is lattice A's corner, LAT_A[5] the point at offset (0.4, 0.4)
ONE = [(2.0, 1.5)]
RF6 = [(1.2, 5.3), (1.3, 5.3), (1.4, 5.3), (1.2, 5.45), (1.3, 5.45), (1.4, 5.45)]
EMPTY = []


def room():
    return Room.from_venue(load_venue())
