"""/api/validation is computed once, outside the server process, shared by concurrent requests and kept on disk.
Computed inside the server it held the interpreter lock for about a minute after every restart (stutter, slow switches)."""

import threading
import time

from backend import results, simulator


class FakePool:
    calls = 0

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def submit(self, fn):
        FakePool.calls += 1
        time.sleep(0.3)                                       # long enough for the second caller to arrive

        class Done:
            @staticmethod
            def result():
                return {"summary": {}, "runs": [], "cell_sizes": [], "n": FakePool.calls}
        return Done()


def setup(monkeypatch, tmp_path):
    replays = tmp_path / "jupedsim"
    replays.mkdir()
    (replays / "jps_a.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(simulator, "REPLAY_DIR", replays)
    monkeypatch.setattr(results, "VALIDATION_CACHE", tmp_path / "cache" / "validation.json")
    monkeypatch.setattr(results, "_Pool", FakePool)
    monkeypatch.setattr(results, "_validation_memo", {})
    FakePool.calls = 0
    return replays


def test_concurrent_requests_compute_once_and_a_restart_reads_the_disk_copy(monkeypatch, tmp_path):
    setup(monkeypatch, tmp_path)
    out = []
    threads = [threading.Thread(target=lambda: out.append(results.validation_shared())) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert FakePool.calls == 1 and len(out) == 3 and all(o["n"] == 1 for o in out)
    assert (tmp_path / "cache" / "validation.json").is_file()
    monkeypatch.setattr(results, "_validation_memo", {})      # a server restart: memory gone, disk copy stays
    assert results.validation_shared()["n"] == 1 and FakePool.calls == 1


def test_changed_replay_files_recompute(monkeypatch, tmp_path):
    replays = setup(monkeypatch, tmp_path)
    results.validation_shared()
    (replays / "jps_b.json").write_text("{}", encoding="utf-8")
    assert results.validation_shared()["n"] == 2 and FakePool.calls == 2
