"""Aisle bottlenecks agree with the stuck spots: a room jammed everywhere (so no spot is slow *relative* to the
others) still lists the aisle where people stood still again and again, ranked by the person-minutes lost there,
with a one-line summary and the spots drawn on the report's map."""
import math
from types import SimpleNamespace

from backend.analysis import analyse
from backend.demo_venue import load_venue
from backend.event_stats import EventStats
from backend.reports import event_report
from backend.report_html import render

STEP = 0.25
SPOT = (4.6, 1.5)          # the aisle between the stage's side and Startup Alley (as in the user's saved run)


def F(x, y):
    return SimpleNamespace(kind="simulated", x=x, y=y)


def uniform_jam(seconds=240.0):
    """Everyone shuffles on the spot all over the room (the whole room is slow), and a group at SPOT stands still
    for 30 s, walks off a few metres and comes back, over and over."""
    venue = load_venue()
    s = EventStats(venue, 0.0)
    crowd = [(2.4, 1.4), (6.5, 1.4), (6.6, 4.8), (3.0, 4.8), (4.5, 5.0), (2.3, 3.0)]
    t = 0.0
    for k in range(int(seconds / STEP)):
        t = k * STEP
        fixes = {f"C{i}": F(x + 0.03 * math.sin(t + i), y + 0.03 * math.cos(t + i)) for i, (x, y) in enumerate(crowd)}
        phase = t % 40.0
        for j in range(3):
            if phase < 30.0:                         # standing still at the spot
                x, y = SPOT[0] + 0.25 * j, SPOT[1] + 0.02 * math.sin(t)
            else:                                    # stepping away and back
                x, y = SPOT[0] + 0.25 * j + (phase - 30.0) * 0.3, SPOT[1] + 0.6
            fixes[f"S{j}"] = F(x, y)
        s.observe(t, fixes, [], lambda tag: None, True)
    s.freeze(t + STEP)
    return s


def test_repeated_stuck_spot_is_a_bottleneck():
    a = analyse(uniform_jam())
    assert a["stuck"]["stuck"] >= 10
    aisles = [b for b in a["bottlenecks"] if b["kind"] == "aisle"]
    assert aisles, a["bottlenecks"]
    top = aisles[0]
    assert math.dist(top["at"], SPOT) < 1.0
    assert top["stuck"] >= 10 and top["lost_min"] > 0
    assert a["bottlenecks"] == sorted(a["bottlenecks"], key=lambda b: -b["lost_min"])     # ranked
    assert a["summary"].startswith("Top bottlenecks: ") and top["near"].lower() in a["summary"].lower()
    assert not any("kept moving" in x for x in a["suggestions"])


def test_report_shows_summary_and_marks_bottlenecks_on_the_map():
    stats = uniform_jam()
    rep = event_report(stats, stats.ended, venue=stats.venue, event_id="20261218-000000", mode="simulation",
                       reviews=[], photos=[])
    html = render(rep, "event", tools=False, venue=stats.venue)
    an = html[html.index("<h2>Analysis</h2>"):]
    first = an[:an.index("<h3>")]
    assert "Top bottlenecks:" in first                                  # the one-line summary leads the section
    assert 'class="bn-mark"' in an                                       # drawn on the report's map
    assert "Each bottleneck:" not in html and "Each <abbr" not in html  # no half-filled template
    assert "kept moving" not in an
