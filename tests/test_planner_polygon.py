"""Edit layout on a polygon venue (the NYCU festival ground): booths move, the outline and the gates stay."""
import json
import time

from backend.demo_venue import load_venue
from backend.layout_planner import LayoutStore

FEST = "nycu_festival"


def _payload(store, name=FEST):
    l = store.read(name)
    return l, {"base": name, "doors": l["doors"], "stage": l["stage"], "booths": l["booths"],
               "barriers": l["barriers"], "closed": l["closed"], "obstacles": l["obstacles"]}


def test_festival_reads_as_booths_only_with_its_outline(tmp_path):
    store = LayoutStore(root=tmp_path)
    l = store.read(FEST)
    assert l["readonly"] is True
    assert l["edit"] == "booths"
    assert l["walkable"]["outer"] and len(l["outside"]) >= 1
    assert any("at" in d for d in l["doors"])
    assert len(l["booths"]) > 16
    assert "OpenStreetMap" in l["attribution"]


def test_festival_as_is_passes_the_checks_quickly(tmp_path):
    store = LayoutStore(root=tmp_path)
    _, p = _payload(store)
    t = time.perf_counter()
    res = store.check(p)
    assert time.perf_counter() - t < 8
    assert res["errors"] == [], res["errors"]
    assert res["unreachable"] == []


def test_a_booth_off_the_grounds_is_refused(tmp_path):
    store = LayoutStore(root=tmp_path)
    l, p = _payload(store)
    out = l["outside"][0]
    b = dict(p["booths"][0])
    x, y = (out[0] + out[2]) / 2, (out[1] + out[3]) / 2
    b["table"], b["area"] = [x, y, x + 2, y + 1], [x, y + 1, x + 2, y + 2.5]
    p["booths"] = [b] + p["booths"][1:]
    res = store.check(p)
    assert any("festival ground" in e for e in res["errors"]), res["errors"]


def test_gates_stay_where_they_are_and_save_keeps_the_outline(tmp_path):
    store = LayoutStore(root=tmp_path)
    l, p = _payload(store)
    p["doors"] = [{"wall": "top", "span": [1, 2], "role": "both"}]      # ignored: the gates are fixed
    b = dict(p["booths"][0])
    b["name"] = "Moved stall"
    p["booths"] = [b] + p["booths"][1:]
    res = store.save("fest-copy", p, title="Festival copy")
    assert res["errors"] == []
    room = json.loads((tmp_path / "fest-copy" / "room.json").read_text(encoding="utf-8"))
    assert room["walkable"] == json.loads((store.folder(FEST) / "room.json").read_text(encoding="utf-8"))["walkable"]
    assert room["doors"] == l["doors"]
    v = load_venue("fest-copy", folder=tmp_path / "fest-copy")
    assert v.walkable is not None and len(v.doors) == len(l["doors"]) and v.booths[0].name == "Moved stall"
