"""Run the actual OBS polling and selection loops with a deterministic clock."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.recording.executor import (
    obs_recording_controller as obs,
    recording_executor as executor,
)
from app.recording.models import RecordingPlan, RecordingSegment


@pytest.fixture
def clock(monkeypatch):
    now = SimpleNamespace(t=100.0)
    now.monotonic = now.time = lambda: now.t

    async def sleep(seconds):
        now.t = round(now.t + seconds, 5)

    async def immediate(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    monkeypatch.setattr(asyncio, "to_thread", immediate)
    for module in (obs, executor):
        monkeypatch.setattr(module, "time", now)
    return now


def test_late_ready_cannot_bypass_timeout_or_reuse_another_session(tmp_path):
    from app.recording.executor.panorama_control import PanoramaControlBridge, PanoramaControlTimeout
    log = tmp_path / "session.log"
    log.write_text("CS2I_RC:previous:READY:op0:1000:1\nCS2I_RC:current:READY:op1:1000:1\n")
    bridge = PanoramaControlBridge(log, "current")
    with pytest.raises(PanoramaControlTimeout):
        asyncio.run(bridge.wait_for("READY", operation_id="op0", timeout_sec=.05))


@pytest.mark.parametrize("operation,delay", [
    ("start", 1.28), ("resume", 2.8), ("pause", 1.1), ("pause", 3.7), ("stop", 5.5),
])
def test_late_state_reconnects_without_repeating_command(monkeypatch, clock, operation, delay):
    ctrl = obs.OBSRecordingController(None, None)
    ctrl._owns_recording = operation != "start"
    clients, calls = [], []

    def status():
        changed = bool(calls) and clock.t >= 100 + delay
        return {
            "outputActive": changed if operation == "start" else not (operation == "stop" and changed),
            "outputPaused": (operation == "pause" and changed) or (operation == "resume" and not changed),
        }

    def connect(**kwargs):
        client = Mock()
        client.get_record_status.side_effect = status
        client.start_record.side_effect = lambda: calls.append("start")
        client.stop_record.side_effect = lambda: calls.append("stop") or "file.mp4"
        clients.append(client)
        return client

    monkeypatch.setattr(ctrl, "_new_client", connect)
    monkeypatch.setattr(ctrl, "_fire_bg", lambda name, _: calls.append(name.split("_")[0]))
    result = asyncio.run(getattr(ctrl, operation + "_record_safe")())
    assert result == ("file.mp4" if operation == "stop" else "ok")
    assert calls == [operation]
    assert sum(c.get_record_status.called for c in clients) >= 2
    assert all(c.disconnect.called for c in clients)


def test_lost_stop_reply_does_not_stop_another_file(monkeypatch, clock):
    ctrl = obs.OBSRecordingController(None, None)
    ctrl._owns_recording = True
    client = Mock()
    client.stop_record.side_effect = TimeoutError("reply lost")
    client.get_record_status.return_value = {"outputActive": True}
    monkeypatch.setattr(ctrl, "_new_client", lambda **_: client)

    async def run():
        with pytest.raises(obs.OBSControlError, match="StopRecord"):
            await ctrl.stop_record_safe()
        with pytest.raises(obs.OBSControlError, match="not confirmed"):
            await ctrl.start_record_safe()
        assert not await ctrl.force_stop_recording()
        client.get_record_status.return_value = {"outputActive": False}
        assert await ctrl.force_stop_recording()
        assert ctrl.confirmed_output_path is None

    asyncio.run(run())
    client.stop_record.assert_called_once()


def _bridge(plan, abort=None):
    for i, seg in enumerate(plan.segments):
        seg.metadata["panorama_operation_id"] = f"op{i}"
    bridge = Mock()
    bridge.is_final.side_effect = lambda op: op == f"op{len(plan.segments)-1}"

    async def wait(event, **kwargs):
        if abort is not None:
            abort.set()
            raise executor.PanoramaControlAborted("aborted")
        return SimpleNamespace(tick=1192 if event == "ENDED" else 1000, observer_mode=2,
                               xuid="", received_monotonic=100.0)

    bridge.wait_for = wait
    return bridge


def test_next_file_reads_directory_on_the_same_queue_connection(monkeypatch, clock):
    ctrl = SimpleNamespace(start_record_safe=AsyncMock(),
                           stop_record_safe=AsyncMock(side_effect=["first.mp4", "second.mp4"]))
    monkeypatch.setattr(executor, "OBSRecordingController", lambda *_: ctrl)
    client = SimpleNamespace(config=None, get_record_directory=Mock(side_effect=["first", "second"]),
                             disconnect=Mock())
    plan = RecordingPlan(request_id="first", request_type="highlight", demo_path="match.dem",
                         tick_rate=64, segments=[RecordingSegment(
                             segment_index=0, source_type="kill", perspective="killer",
                             target_player_name="", target_steamid64="", start_tick=1000,
                             end_tick=1192, safe_seek_tick=680)])

    runner = executor.RecordingExecutor(client, panorama_control=_bridge(plan))

    async def run():
        for name in ("first", "second"):
            result = await runner.execute(plan.model_copy(update={"request_id": name}))
            assert result.success and result.obs_record_directory == name
            assert result.output_path == name + ".mp4"
            client.disconnect.assert_not_called()

    asyncio.run(run())
    assert ctrl.start_record_safe.await_count == ctrl.stop_record_safe.await_count == 2


@pytest.mark.parametrize("failure", ["pause", "fallback", "stop", "resume", "abort"])
def test_terminal_boundary_never_continues_or_reports_success(monkeypatch, clock, failure):
    abort = asyncio.Event()
    ctrl = SimpleNamespace(
        start_record_safe=AsyncMock(), resume_record_safe=AsyncMock(),
        pause_record_safe=AsyncMock(return_value="ok"), stop_record_safe=AsyncMock(),
        force_stop_recording=AsyncMock(return_value=True), confirmed_output_path="partial.mp4",
    )
    if failure == "fallback":
        ctrl.pause_record_safe.return_value = "fallback_stopped"
    elif failure != "abort":
        getattr(ctrl, failure + "_record_safe").side_effect = obs.OBSControlError(failure + " failed")
    monkeypatch.setattr(executor, "OBSRecordingController", lambda *_: ctrl)
    count = 1 if failure == "stop" else 3
    plan = RecordingPlan(request_id="slow", request_type="highlight", demo_path="match.dem",
                         tick_rate=64, segments=[
        RecordingSegment(segment_index=i, source_type="kill", perspective="killer",
                         target_player_name="", target_steamid64="", start_tick=1000, end_tick=1192, safe_seek_tick=680)
        for i in range(count)
    ])
    client = SimpleNamespace(config=None, get_record_directory=lambda: "output", disconnect=Mock())
    bridge = _bridge(plan, abort if failure == "abort" else None)
    result = asyncio.run(executor.RecordingExecutor(client, abort_event=abort, panorama_control=bridge).execute(plan))
    assert not result.success and result.error
    assert result.output_path is None
    if failure == "abort":
        ctrl.start_record_safe.assert_not_awaited()
        assert result.error == "aborted"
    else:
        assert result.segment_results[-1].status != "ok"
        assert ctrl.stop_record_safe.await_count == (0 if failure == "fallback" else 1)
    if failure != "resume":
        ctrl.resume_record_safe.assert_not_awaited()
        assert all(call.args[1] != "next" for call in bridge.acknowledge.call_args_list)


@pytest.mark.parametrize("failure", ["connect", "status"])
def test_transient_status_failure_does_not_repeat_pause(monkeypatch, clock, failure):
    ctrl = obs.OBSRecordingController(None, None)
    ctrl._owns_recording = True
    bad, good = Mock(), Mock()
    if failure == "connect":
        bad.connect.side_effect = ConnectionError("offline")
    else:
        bad.get_record_status.side_effect = TimeoutError("stale connection")
    good.get_record_status.return_value = {"outputActive": True, "outputPaused": True}
    fire = Mock()
    monkeypatch.setattr(ctrl, "_new_client", Mock(side_effect=[bad, good]))
    monkeypatch.setattr(ctrl, "_fire_bg", fire)
    assert asyncio.run(ctrl.pause_record_safe()) == "ok"
    fire.assert_called_once_with("pause_record", "PauseRecord")
    bad.disconnect.assert_called_once()
    good.disconnect.assert_called_once()


def test_missing_active_state_is_not_proof_of_stop():
    from app.env_utils import OBSConfig
    from app.recording.executor.obs_client import OBSClient, OBSRecordError

    client = OBSClient(OBSConfig())
    client._ws = SimpleNamespace(call=lambda _: SimpleNamespace(status=True, datain={}))
    with pytest.raises(OBSRecordError, match="missing active state"):
        client.get_record_status()

@pytest.mark.parametrize("detail,confirmed", [
    ("Invalid password", True),
    ("Empty response to Identify, password may be inconnect.", False),
    ("Connection refused", False),
    ("Authentication timeout", False),
])
def test_obs_password_failure_requires_explicit_rejection(detail, confirmed):
    from app.obs_director import _obs_password_rejected

    assert _obs_password_rejected(Exception(detail)) is confirmed


def test_connection_check_forwards_only_confirmed_password_failure(monkeypatch, tmp_path):
    from app.api import obs
    from app.env_utils import AppConfig, OBSConfig

    path = tmp_path / "obs64.exe"
    path.touch()
    cfg = AppConfig(obs=OBSConfig(obs_path=str(path)))
    monkeypatch.setattr(obs, "load_config", lambda: cfg)
    monkeypatch.setattr(obs, "_is_obs_process_running", lambda _: True)
    probe = Mock(return_value={"ok": False, "error_code": "OBS_PASSWORD_REJECTED", "error": "private"})
    monkeypatch.setattr("app.obs_director.OBSDirector.test_obs_connection", probe)
    data = obs.obs_config_check(None)
    assert data["connected"] is False and data["error_code"] == "OBS_PASSWORD_REJECTED"
    assert "private" not in str(data)
    probe.assert_called_once()
