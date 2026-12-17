"""LEAPS / Qorvo tag-stream CSV parser and validation (backend/leaps_csv.py). Small synthetic files only."""
import pytest

from backend import leaps_csv as lc

HEADER = "seq,received_at,network_id,tag_id,label,x,y,z,quality,hz,device_timestamp_us,topic\n"


def row(seq, t_us, x, y, z=-1.0, tag="dc17", recv="23:03:56.049"):
    return f"{seq},{recv},0fff,{tag},ID{tag.upper()},{x},{y},{z},11,10.0,{t_us},leaps/0fff/node/uplink/location/{tag}\n"


def make(n=20, dt_us=100_000, tag="dc17", start=1797433435958953):
    return HEADER + "".join(row(i + 1, start + i * dt_us, -1.0 + 0.05 * i, 2.0, tag=tag) for i in range(n))


def test_parses_frames_relative_to_the_first_timestamp():
    frames = lc.parse(make(5))
    assert [f.t for f in frames] == pytest.approx([0.0, 0.1, 0.2, 0.3, 0.4])
    assert frames[0].tag == "dc17" and frames[0].x == pytest.approx(-1.0) and frames[0].y == 2.0
    assert frames[0].z == pytest.approx(-1.0)


def test_bytes_and_bom_accepted():
    frames = lc.parse(("﻿" + make(3)).encode("utf-8"))
    assert len(frames) == 3


def test_sorted_by_time_and_several_tags():
    text = HEADER + row(2, 200_000, 1, 1) + row(1, 100_000, 0, 0) + row(3, 150_000, 5, 5, tag="ab01")
    frames = lc.parse(text)
    assert [f.t for f in frames] == pytest.approx([0.0, 0.05, 0.1])
    assert lc.tags_of(frames) == ["ab01", "dc17"]


def test_received_at_used_without_device_timestamp():
    text = "tag_id,x,y,received_at\n" + "dc17,0,0,23:59:59.900\n" + "dc17,1,0,00:00:00.100\n"
    frames = lc.parse(text)
    assert [f.t for f in frames] == pytest.approx([0.0, 0.2])   # past midnight still counts forward


@pytest.mark.parametrize("bad, msg", [
    ("", "empty"),
    ("a,b,c\n1,2,3\n", "column"),
    (HEADER, "no rows"),
    (HEADER + row(1, 0, "nan", 1), "no usable"),
])
def test_rejects_bad_files(bad, msg):
    with pytest.raises(ValueError, match=msg):
        lc.parse(bad)


def test_rejects_too_many_bad_rows():
    text = make(10) + "".join(row(100 + i, 9_999_999_999 + i, "x", 1) for i in range(5))
    with pytest.raises(ValueError, match="rows"):
        lc.parse(text)


def test_skips_a_few_bad_rows_and_out_of_range_values():
    text = make(20) + row(99, 1797433435958953 + 3_000_000, 999, 1)   # |x| > 50 m: dropped
    assert len(lc.parse(text)) == 20


def test_rejects_bad_tag_ids():
    with pytest.raises(ValueError, match="tag"):
        lc.parse(make(3, tag="d c<17"))


def test_size_cap():
    with pytest.raises(ValueError, match="large"):
        lc.parse(b"x" * (lc.MAX_BYTES + 1))


def test_row_cap(monkeypatch):
    monkeypatch.setattr(lc, "MAX_ROWS", 10)
    with pytest.raises(ValueError, match="rows"):
        lc.parse(make(11))


def test_duration_and_effective_rate():
    frames = lc.parse(make(11))
    assert lc.duration(frames) == pytest.approx(1.0)
