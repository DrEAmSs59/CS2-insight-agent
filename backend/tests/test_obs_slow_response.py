"""Run the actual OBS polling and selection loops with a deterministic clock."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.recording.executor import (
    demo_controller as demo,
    gsi_verifier as gsi,
    obs_recording_controller as obs,
    recording_executor as executor,
    spec_controller as spec,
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
    for module in (demo, spec, obs, executor):
        monkeypatch.setattr(module, "time", now)
    return now


@pytest.mark.parametrize("kind,expected", [
    ("stale", False), ("silent", False), ("roster", False), ("loading", False),
    ("wrong", False), ("lost", False), ("late", True), ("fresh", True),
    ("lost_once", True), ("first_attempt_only", False),
])
def test_only_fresh_target_after_actual_dispatch(monkeypatch, clock, kind, expected):
    sends = []

    def send(commands):
        sends.append(commands)
        return kind != "lost" and not (kind == "lost_once" and len(sends) == 1)

    def status():
        at = clock.t
        if kind == "stale" or (kind == "first_attempt_only" and len(sends) == 2):
            at = 100.0 if kind == "stale" else 102.4
        player = {"steamid": "target"}
        if kind in ("wrong", "first_attempt_only") or (kind == "late" and at < 104.9):
            player = {"steamid": "other"}
        if kind in ("roster", "silent"):
            player = {}
        return {
            "last_payload_at": at,
            "last_ready_at": 99 if kind == "loading" else at,
            "last_payload": {
                "player": player,
                "allplayers": {"p": {"observer_slot": 0, "steamid": "target"}} if kind == "roster" else {},
            },
        }

    monkeypatch.setattr(spec, "inject_console_sequence", send)
    monkeypatch.setattr(gsi, "gsi_status", status)
    warnings = []
    ok = asyncio.run(executor._spec_by_slot_with_retry(11, "name", "target", warnings, 0))
    assert ok is expected
    assert len(sends) == (1 if kind == "fresh" else 2)
    assert all(cmds[-1] == "spec_player 11" for cmds in sends)
    assert bool(warnings) != expected
    assert clock.t <= 107.2


@pytest.mark.parametrize("ready_at,ok", [(100.5, True), (102.7, True), (110, False)])
def test_seek_waits_for_world_after_delivery_retry(monkeypatch, clock, ready_at, ok):
    send = Mock(side_effect=[False, True])
    monkeypatch.setattr(demo, "inject_console_sequence", send)
    monkeypatch.setattr(demo, "gsi_status", lambda: {
        "last_ready_at": ready_at if clock.t >= ready_at else 99,
        "last_payload_at": ready_at if clock.t >= ready_at else 99,
    })
    assert asyncio.run(demo.gototick(600)) is ok
    assert send.call_count == 2
    assert 101.5 <= clock.t <= 104.3
    if ok:
        assert clock.t >= ready_at


def test_lost_seek_never_counts_as_success(monkeypatch, clock):
    send = Mock(side_effect=[OSError("focus"), False])
    monkeypatch.setattr(demo, "inject_console_sequence", send)
    with pytest.raises(demo.DemoSeekError, match="not delivered"):
        asyncio.run(demo.gototick(600))
    assert send.call_count == 2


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


def test_next_file_reads_directory_on_the_same_queue_connection(monkeypatch, clock):
    ctrl = SimpleNamespace(start_record_safe=AsyncMock(),
                           stop_record_safe=AsyncMock(side_effect=["first.mp4", "second.mp4"]))
    monkeypatch.setattr(executor, "OBSRecordingController", lambda *_: ctrl)
    for name in ("gototick", "demo_pause", "demo_resume", "demo_pause_silent_attempt",
                 "demo_pause_silent_strict", "demo_resume_silent_strict", "_record_until_tick"):
        monkeypatch.setattr(executor, name, AsyncMock(return_value=True))
    client = SimpleNamespace(config=None, get_record_directory=Mock(side_effect=["first", "second"]),
                             disconnect=Mock())
    runner = executor.RecordingExecutor(client, abort_event=asyncio.Event())
    plan = RecordingPlan(request_id="first", request_type="highlight", demo_path="match.dem",
                         tick_rate=64, segments=[RecordingSegment(
                             segment_index=0, source_type="kill", perspective="killer",
                             target_player_name="", target_steamid64="", start_tick=1000,
                             end_tick=1192, safe_seek_tick=680)])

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
    for name in ("gototick", "demo_pause", "demo_resume", "demo_pause_silent_attempt",
                 "demo_resume_silent_strict", "_record_until_tick"):
        monkeypatch.setattr(executor, name, AsyncMock(return_value=True))
    monkeypatch.setattr(executor, "demo_pause_silent_strict", AsyncMock(return_value=False))
    if failure == "abort":
        executor.demo_resume.side_effect = lambda: abort.set() or True
    count = 1 if failure == "stop" else 3
    plan = RecordingPlan(request_id="slow", request_type="highlight", demo_path="match.dem",
                         tick_rate=64, segments=[
        RecordingSegment(segment_index=i, source_type="kill", perspective="killer",
                         target_player_name="", target_steamid64="", start_tick=1000, end_tick=1192, safe_seek_tick=680)
        for i in range(count)
    ])
    client = SimpleNamespace(config=None, get_record_directory=lambda: "output", disconnect=Mock())
    result = asyncio.run(executor.RecordingExecutor(client, abort_event=abort).execute(plan))
    assert not result.success and result.error
    assert executor.gototick.await_count == (2 if failure == "resume" else 1)
    if failure == "abort":
        ctrl.start_record_safe.assert_not_awaited()
        assert result.error == "aborted"
    else:
        assert result.output_path == "partial.mp4"
        assert result.segment_results[-1].status != "ok"
        ctrl.force_stop_recording.assert_awaited_once()
    if failure != "resume":
        ctrl.resume_record_safe.assert_not_awaited()
        executor.demo_pause.assert_not_awaited()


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


@pytest.mark.parametrize("cancel", [True, False])
def test_only_undelivered_playback_key_retries(monkeypatch, clock, cancel):
    event = asyncio.Event()
    if cancel:
        event.set()
    tap = AsyncMock(side_effect=[False, True])
    monkeypatch.setattr(executor, "demo_resume_silent_strict", tap)
    engine = executor.RecordingExecutor(SimpleNamespace(config=None), abort_event=event)
    assert asyncio.run(engine._resume_demo_for_capture()) is (not cancel)
    assert tap.await_count == (1 if cancel else 2)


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
