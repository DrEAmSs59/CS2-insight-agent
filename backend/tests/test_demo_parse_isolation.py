import pytest

from app import demo_parse_isolation


def test_full_match_jobs_share_a_budget_and_release_it_on_failure(monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    run = demo_parse_isolation.run_parse_worker
    slots = demo_parse_isolation._full_match_slots
    started = threading.Barrier(3, timeout=5)
    finish = threading.Event()

    def execute(action, payload):
        if action == "score_damage":
            return "ready"
        started.wait()
        assert finish.wait(5)
        if action == "analyze_batch":
            raise demo_parse_isolation.IsolatedParseError("failed")
        return action

    monkeypatch.setattr(demo_parse_isolation, "_execute_parse_worker", execute)
    with ThreadPoolExecutor(max_workers=3) as pool:
        analysis = pool.submit(run, "analyze_batch")
        replay = pool.submit(run, "materialize_replay")
        try:
            started.wait()
            assert not slots.acquire(blocking=False)
            assert pool.submit(run, "score_damage").result(timeout=3) == "ready"
        finally:
            finish.set()
        assert replay.result() == "materialize_replay"
        with pytest.raises(demo_parse_isolation.IsolatedParseError):
            analysis.result()
    assert slots.acquire(blocking=False)
    assert slots.acquire(blocking=False)
    slots.release(2)


def test_metadata_inspection_has_a_shorter_deadline(monkeypatch):
    monkeypatch.delenv("CS2_INSIGHT_DEMO_INSPECT_TIMEOUT_SEC", raising=False)
    monkeypatch.delenv("CS2_INSIGHT_PARSE_WORKER_TIMEOUT_SEC", raising=False)

    assert demo_parse_isolation._timeout_seconds("inspect") == 30.0
    assert demo_parse_isolation._timeout_seconds("analyze_batch") == 240.0


def test_worker_deadlines_remain_developer_overridable(monkeypatch):
    monkeypatch.setenv("CS2_INSIGHT_DEMO_INSPECT_TIMEOUT_SEC", "18")
    monkeypatch.setenv("CS2_INSIGHT_PARSE_WORKER_TIMEOUT_SEC", "90")

    assert demo_parse_isolation._timeout_seconds("players") == 18.0
    assert demo_parse_isolation._timeout_seconds("analyze") == 90.0


def test_multi_player_worker_rejects_malformed_success(monkeypatch):
    monkeypatch.setattr(demo_parse_isolation, "run_parse_worker", lambda *_args, **_kwargs: [])

    with pytest.raises(demo_parse_isolation.IsolatedParseError):
        demo_parse_isolation.analyze_multi_isolated("match.dem", ["alpha"])


def test_supported_map_analysis_does_not_start_a_second_worker(monkeypatch):
    workspace = {"map_name": "de_dust2", "rounds": [{"round_number": 1}]}
    analysis = {"alpha": {"clips": []}, "__analysis_workspace__": workspace}
    calls = []

    def worker(action, **kwargs):
        calls.append(action)
        assert action == "analyze_batch"
        return analysis

    monkeypatch.setattr(demo_parse_isolation, "run_parse_worker", worker)
    result = demo_parse_isolation.analyze_multi_isolated("match.dem", ["alpha"])
    assert calls == ["analyze_batch"]
    assert result["alpha"] == {"clips": []}


def test_analyze_batch_defers_replay_parquet(monkeypatch):
    from app import parse_worker

    class _FakeResult:
        def to_dict(self):
            return {"clips": [{"id": "a"}]}

    class _FakeAnalyzer:
        has_player_keyboard_input = None
        analysis_workspace = {"rounds": [{"round_number": 1, "start_tick": 1, "end_tick": 64}]}

        def __init__(self, _path):
            pass

        def analyze_multi_players(self, _players, freeze_to_death_rounds=None):
            return {"alpha": _FakeResult()}

    monkeypatch.setattr(parse_worker, "DemoAnalyzer", _FakeAnalyzer)

    def fail_materialize(**_kwargs):
        raise AssertionError("analyze_batch must not materialize replay parquet")

    monkeypatch.setattr(
        "app.features.demo_analysis.replay_match_cache.materialize_match_replay_parquet_impl",
        fail_materialize,
    )

    result = parse_worker._run(
        {
            "action": "analyze_batch",
            "dem_path": "match.dem",
            "target_players": ["alpha"],
        }
    )

    assert result["alpha"] == {"clips": [{"id": "a"}]}
    assert result["__has_player_keyboard_input__"] is None
    assert result["__analysis_workspace__"]["replay_cache"] == {
        "status": "deferred",
        "reason": "materialized on first 2D replay open",
    }


def _fake_analyzer_class():
    class _FakeResult:
        def to_dict(self):
            return {"clips": [{"id": "a"}]}

    class _FakeAnalyzer:
        has_player_keyboard_input = None
        analysis_workspace = {"rounds": [{"round_number": 1, "start_tick": 1, "end_tick": 64}]}

        def __init__(self, _path):
            pass

        def analyze(self, _target, freeze_to_death_rounds=None):
            return _FakeResult()

        def analyze_multi_players(self, _players, freeze_to_death_rounds=None):
            return {"alpha": _FakeResult()}

    return _FakeAnalyzer


def test_analyze_batch_records_missing_keyboard_carriers(monkeypatch, tmp_path):
    from app import parse_worker
    import test_input_track as fixtures

    demo = fixtures._write_demo(
        tmp_path,
        [fixtures._frame(7, 1, fixtures._packet_proto(fixtures._packet_data([(8, b"tick")])))],
    )
    monkeypatch.setattr(parse_worker, "DemoAnalyzer", _fake_analyzer_class())
    result = parse_worker._run(
        {
            "action": "analyze_batch",
            "dem_path": str(demo),
            "target_players": ["alpha"],
        }
    )
    assert result["__has_player_keyboard_input__"] is False
    assert result["alpha"] == {"clips": [{"id": "a"}]}


def test_analyze_records_svc_usercmd_carriers(monkeypatch, tmp_path):
    from app import parse_worker
    import test_input_track as fixtures

    demo = fixtures._write_demo(
        tmp_path,
        [fixtures._frame(7, 42, fixtures._packet_proto(fixtures._packet_data([(76, b"cmd")])))],
    )
    monkeypatch.setattr(parse_worker, "DemoAnalyzer", _fake_analyzer_class())
    result = parse_worker._run(
        {
            "action": "analyze",
            "dem_path": str(demo),
            "target_player": "alpha",
        }
    )
    assert result["has_player_keyboard_input"] is True
    assert result["clips"] == [{"id": "a"}]
