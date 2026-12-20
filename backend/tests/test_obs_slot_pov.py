"""OBS entity targets, same-controller retries and preparation re-seeks."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.recording.executor import recording_executor as executor
from app.recording.executor.panorama_control import build_recording_control_payload
from app.recording.executor.spec_controller import obs_spec_slot
from app.recording.models import RecordingPlan, RecordingSegment, RecordingRequestDTO
from app.recording.plan_builder import build_plan
from app.recording.obs_targets import prepare_obs_plan_targets
from pathlib import Path


def segment():
    return RecordingSegment(
        segment_index=0, source_type="kill", perspective="killer",
        start_tick=1000, end_tick=1192, safe_seek_tick=680,
        target_player_name="target", target_steamid64="76561198416537313",
        target_spec_slot=4,
    )


@pytest.mark.parametrize("filename,server,offset", [
    ("cached.dem", "5EPlay", 1),
    ("cached.dem", "完美世界竞技平台", 1),
    ("cached.dem", "Perfect World", 1),
    ("g123-match.dem", "", 1),
    ("pvp-match.dem", "", 1),
    ("5e-match.dem", "", 1),
    ("perfectworld-match.dem", "", 1),
    ("match.dem", "Valve", 0),
    ("faceit-match.dem", "", 0),
    ("match.dem", "", 0),
])
def test_plans_keep_raw_slots_and_obs_uses_real_controller(filename, server, offset):
    dto = RecordingRequestDTO.model_validate({
        "request_id": "slot", "request_type": "timeline_kill", "source_type": "kill",
        "demo": {"demo_path": "I:/cache/hash.dem", "demo_filename": filename,
                 "server_name": server, "map_name": "de_dust2", "tick_rate": 64,
                 "first_tick": 0, "demo_end_tick": 10000, "final_round": 20,
                 "final_round_start_tick": 9000, "final_round_end_tick": 9900},
        "target_player": {"name": "target", "steamid64": "76561198416537313", "spec_slot": 4},
        "events": [{"event_type": "kill", "tick": 1000, "round": 1,
                    "killer": {"name": "target", "steamid64": "76561198416537313", "spec_slot": 4},
                    "victim": {"name": "victim", "steamid64": "76561198416537314", "spec_slot": 7},
                    "target_player": {"name": "target", "steamid64": "76561198416537313", "spec_slot": 4},
                    "perspective": "killer"}],
    })
    plan = build_plan(dto)
    assert plan.segments
    prepared = prepare_obs_plan_targets([plan], Path(plan.demo_path), resolver=lambda *_: [
        {"slot": 11, "pawn": 2819, "steamid64": "76561198416537313", "seek_tick": 680}
        for _ in plan.segments
    ])[0]
    for item in plan.segments:
        assert item.target_spec_slot == 4
        assert obs_spec_slot(item, plan.demo_path) is None
    restored = RecordingPlan.model_validate_json(prepared.model_dump_json())
    assert restored.segments[0].target_spec_slot == 4


def test_old_saved_plan_must_be_resolved_again_instead_of_guessing_by_filename():
    item = segment()
    item.metadata["obs_spec_slot_offset"] = 1
    assert obs_spec_slot(item, r"I:\cache\g123-test.dem") is None
    assert obs_spec_slot(item, "test.dem") is None
    item.target_spec_slot = None
    assert obs_spec_slot(item, "pvp-test.dem") is None


@pytest.mark.parametrize("slot,steamid", [(None, "id"), (11, "")])
def test_unresolved_target_is_not_selected_by_name(slot, steamid):
    from app.recording.executor.panorama_control import PanoramaControlError
    item = segment()
    item.target_steamid64 = steamid
    item.metadata["obs_controller_slot"] = slot
    plan = RecordingPlan(request_id="missing", request_type="highlight", demo_path="hash.dem",
                         tick_rate=64, segments=[item])
    with pytest.raises(PanoramaControlError, match="identity"):
        build_recording_control_payload([plan], session_id="test")


@pytest.mark.parametrize("receipt", ["wrong_player", "wrong_mode", "wrong_tick", "matched"])
def test_executor_checks_actual_paused_target_before_start(monkeypatch, receipt):
    item = segment()
    item.metadata.update(obs_controller_slot=11, obs_spec_slot_offset=1)
    plan = RecordingPlan(request_id="slot-test", request_type="highlight", demo_path="hash.dem",
                         tick_rate=64, segments=[item])
    payload = build_recording_control_payload([plan], session_id="test")
    assert payload["segments"][0]["target_slot"] == 11 and item.target_spec_slot == 4
    controller = SimpleNamespace(start_record_safe=AsyncMock(), stop_record_safe=AsyncMock(return_value="out.mp4"))
    monkeypatch.setattr(executor, "OBSRecordingController", lambda *_: controller)
    bridge = Mock()
    bridge.is_final.return_value = True
    bridge.wait_for = AsyncMock(return_value=SimpleNamespace(
        tick=1020 if receipt == "wrong_tick" else 1000, received_monotonic=1.0,
        observer_mode=3 if receipt == "wrong_mode" else 2,
        xuid="0" if receipt == "wrong_player" else item.target_steamid64))
    obs = SimpleNamespace(config=None, get_record_directory=lambda: "output")
    result = asyncio.run(executor.RecordingExecutor(obs, panorama_control=bridge).execute(plan))
    if receipt == "matched":
        assert result.success
        bridge.acknowledge.assert_called_once_with("op0", "start")
    else:
        assert not result.success and "READY" in result.error
        controller.start_record_safe.assert_not_called()
        bridge.acknowledge.assert_not_called()
