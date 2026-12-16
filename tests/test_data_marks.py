def test_needs_data_skips_with_the_missing_path(tmp_path, monkeypatch):
    import data_marks
    monkeypatch.setattr(data_marks, "DATA", tmp_path)
    mark = data_marks.needs_data("jupedsim/narrow.json")
    assert mark.args[0] is True
    assert mark.kwargs["reason"].startswith("needs data/jupedsim/narrow.json")
    (tmp_path / "jupedsim").mkdir(); (tmp_path / "jupedsim" / "narrow.json").write_text("[]")
    assert data_marks.needs_data("jupedsim/narrow.json").args[0] is False
