"""Recording planning stays rule-based, including requests saved by older clients."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.recording.api import build_v3_recorded_clip_meta, router
from app.obs_director import _v3_clip_dict_for_rename
from app.recording.models import RecordingRequestDTO
from app.recording.plan_builder import build_plan


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        yield client


def _request(tmp_path, request_type, interleaved):
    player = {"name": "player", "steamid64": "1", "spec_slot": 1}
    victim = {"name": "opponent", "steamid64": "2", "spec_slot": 2}
    return {
        "request_id": "manual-plan",
        "request_type": request_type,
        "source_type": "kill",
        "demo": {
            "demo_path": str(tmp_path / "missing.dem"),
            "demo_filename": "missing.dem",
            "map_name": "de_mirage",
            "tick_rate": 64,
            "first_tick": 0,
            "demo_end_tick": 50000,
            "final_round": 10,
            "final_round_start_tick": 0,
            "final_round_end_tick": 0,
        },
        "target_player": player,
        "events": [
            {"event_type": "kill", "tick": tick, "round": 5,
             "killer": player, "victim": victim, "target_player": player,
             "perspective": "killer"}
            for tick in (10000, 10400, 18000)
        ],
        "options": {"enable_victim_pov": True, "interleave_pov_pairs": interleaved},
    }


def test_removed_preview_endpoint_is_not_registered_or_advertised(client):
    assert client.post("/api/recording/ai-director/preview", json={}).status_code == 404
    schema = client.get("/openapi.json").json()
    assert "/api/recording/ai-director/preview" not in schema["paths"]
    assert "use_ai_director" not in schema["components"]["schemas"]["RecordingOptions"]["properties"]


@pytest.mark.parametrize("grouped", [False, True])
def test_standalone_defuse_uses_saved_window_and_defuser_pov(client, tmp_path, grouped):
    payload = _request(tmp_path, "highlight", not grouped)
    payload.update(source_type="defuse", events=[], source_ref={
        "defuse_window": {"round": 6, "start_tick": 32039, "end_tick": 32551},
    })
    payload["options"]["group_victim_replays"] = grouped
    response = client.post("/api/recording/plan", json=payload)
    assert response.status_code == 200
    segment, = response.json()["active_segments"]
    assert (segment["start_tick"], segment["end_tick"], segment["round"]) == (32039, 32551, 6)
    assert (segment["source_type"], segment["perspective"], segment["anchor_ticks"]) == ("defuse", "main", [])
    assert segment["target_steamid64"] == payload["target_player"]["steamid64"]
    assert response.json()["estimated_duration_sec"] == 8
    dto = RecordingRequestDTO.model_validate(payload)
    meta = build_v3_recorded_clip_meta(dto, build_plan(dto), {})
    assert (meta["round"], meta["kill_count"], meta["kill_ticks"]) == (6, 0, [])
    assert _v3_clip_dict_for_rename(dto)["round"] == 6


@pytest.mark.parametrize("request_type", ["highlight", "kill_compilation"])
def test_replay_order_keeps_the_configured_windows(client, tmp_path, request_type):
    payload = _request(tmp_path, request_type, False)
    payload["events"] = payload["events"][::2]  # Separate main shots in both modes.
    payload["options"].update({
        f"{request_type}_post_sec": 2.0,
        "victim_pov_pre_sec": 1.5,
        "victim_pov_post_sec": 0.75,
    })
    windows = []
    for interleaved in (False, True):
        payload["options"]["interleave_pov_pairs"] = interleaved
        response = client.post("/api/recording/plan", json=payload)
        assert response.status_code == 200
        segments = response.json()["active_segments"]
        windows.append(sorted((s["perspective"], s["start_tick"], s["end_tick"]) for s in segments))
        for segment in segments:
            tick = segment["anchor_ticks"][0]
            if segment["perspective"] == "killer":
                assert segment["end_tick"] == tick + 128
            else:
                assert (segment["start_tick"], segment["end_tick"]) == (tick - 96, tick + 48)
    assert windows[0] == windows[1]


@pytest.mark.parametrize("request_type", ["highlight", "kill_compilation"])
@pytest.mark.parametrize("interleaved", [False, True])
def test_legacy_ai_option_does_not_change_manual_preview_or_execution(client, tmp_path, request_type, interleaved):
    payload = _request(tmp_path, request_type, interleaved)
    expected = client.post("/api/recording/plan", json=payload)
    assert expected.status_code == 200
    payload["options"]["use_ai_director"] = True
    preview = client.post("/api/recording/plan", json=payload)
    assert preview.status_code == 200
    assert preview.json() == expected.json()

    dto = RecordingRequestDTO.model_validate(payload)
    assert "use_ai_director" not in dto.options.model_dump()
    plan = build_plan(dto)
    assert [(s["start_tick"], s["end_tick"], s["perspective"]) for s in preview.json()["active_segments"]] == [
        (s.start_tick, s.end_tick, s.perspective.value) for s in plan.segments
    ]
    perspectives = [s.perspective.value for s in plan.segments]
    if interleaved:
        assert perspectives == ["killer", "victim"] * 3
    else:
        assert perspectives == ["killer"] * 2 + ["victim"] * 3
