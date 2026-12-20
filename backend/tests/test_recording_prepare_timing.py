"""Use observed paused Demo ticks even when preparing a cut takes several seconds."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.recording.executor import recording_executor as executor
from app.recording.models import RecordingPlan, RecordingSegment


@pytest.mark.parametrize("delay,tick,accepted", [(4.7, 1000, True), (5.3, 1000, True), (5.3, 1005, False)])
def test_prepare_latency_does_not_move_capture_window(monkeypatch, delay, tick, accepted):
    bridge = Mock()
    obs = Mock()
    ctrl = SimpleNamespace(start_record_safe=AsyncMock(), stop_record_safe=AsyncMock(return_value="ok.mp4"))
    monkeypatch.setattr(executor, "OBSRecordingController", lambda *_: ctrl)
    now = [100.0]
    monkeypatch.setattr(executor, "time", SimpleNamespace(time=lambda: now[0], monotonic=lambda: now[0]))

    async def wait(event, **kwargs):
        if event == "READY":
            assert not ctrl.start_record_safe.called
            now[0] += delay
        if event == "ENDED":
            now[0] += 3
        return SimpleNamespace(tick=1192 if event == "ENDED" else tick, observer_mode=2,
                               xuid="123", received_monotonic=now[0])

    bridge.wait_for = wait
    bridge.is_final.return_value = True
    plan = RecordingPlan(request_id="timing", request_type="highlight", demo_path="test.dem",
                         tick_rate=64, segments=[RecordingSegment(
                             segment_index=0, source_type="kill", perspective="killer",
                             target_player_name="p", target_steamid64="123", start_tick=1000,
                             end_tick=1192, safe_seek_tick=680, metadata={"panorama_operation_id": "op0"})])
    result = asyncio.run(executor.RecordingExecutor(obs, panorama_control=bridge).execute(plan))
    assert result.success is accepted
    if accepted:
        assert result.recording_stopped_at - result.recording_started_at == 3
    else:
        ctrl.start_record_safe.assert_not_called()
        bridge.acknowledge.assert_not_called()
