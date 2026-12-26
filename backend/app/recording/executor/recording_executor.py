import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

from ..models import RecordingPlan, RecordingSegment, SourceType, Perspective
from ..platform_utils import voice_listen_mask_console_commands
from ..obs_targets import obs_prepare_tick
from .obs_client import OBSClient
from .obs_recording_controller import OBSRecordingController, OBSControlError
from .obs_fade_controller import OBSFadeController
from .demo_controller import (
    gototick, demo_resume, demo_pause,
    demo_pause_silent, demo_pause_silent_attempt, demo_pause_silent_strict, demo_resume_silent_strict,
    DemoSeekError, inject_console_sequence,
)
from .kill_markers import KillMarkerTimeline
from .panorama_control import (
    PanoramaControlAborted,
    PanoramaControlBridge,
    PanoramaControlError,
)
from .spec_controller import obs_spec_slot, spec_by_slot
from .gsi_verifier import verify_spec_target

logger = logging.getLogger(__name__)


class VoiceIsolationError(RuntimeError):
    """A managed voice mask could not be applied before recording a segment."""


async def _inject_voice_listen_mask(mask: int) -> None:
    commands = voice_listen_mask_console_commands(mask)
    try:
        ok = await asyncio.to_thread(inject_console_sequence, commands)
    except Exception as exc:
        raise VoiceIsolationError(f"voice mask injection raised: {exc}") from exc
    if ok is not True:
        raise VoiceIsolationError("voice mask injection returned false")


# If prepare work exceeds the prepare→start wall-clock budget, re-seek instead of drifting past start_tick.
_SPEC_OVERSHOOT_RESYNC_SEC: float = 0.2

# Poll interval for the round-segment tick watcher.
_TICK_WATCHER_POLL_SEC: float = 0.1
# Log the tick watcher status every N polls (0.1s * 50 = 5s).
_TICK_WATCHER_LOG_EVERY: int = 50


def _resolve_prepare_timing(pre_roll_sec: float, prepare_elapsed_sec: float) -> tuple[float, float, bool]:
    """Return (record_overhead, remaining_wait, needs_resync) for a segment pre-roll.

    ``prepare_elapsed_sec`` must include *all* work while the demo is playing
    after its prepare seek: player spectating, voice configuration, and any
    post-spec console commands.  Measuring only the spec step lets later
    console injection consume the configured pre-event window.
    """
    overhead_sec = max(0.0, prepare_elapsed_sec - pre_roll_sec)
    return (
        overhead_sec,
        max(0.0, pre_roll_sec - prepare_elapsed_sec),
        overhead_sec > _SPEC_OVERSHOOT_RESYNC_SEC,
    )


def _get_gsi_current_round() -> Optional[int]:
    """Return the current round number from the latest GSI payload, or None."""
    try:
        from ...gsi_ready import gsi_status
        status = gsi_status()
        payload = status.get("last_payload") if isinstance(status, dict) else None
        if not isinstance(payload, dict) or not payload:
            return None
        map_obj = payload.get("map")
        if not isinstance(map_obj, dict):
            return None
        val = map_obj.get("round")
        if val is None:
            return None
        return int(val)
    except Exception:
        return None


def _get_gsi_round_phase() -> Optional[str]:
    """Return the current round phase string from the latest GSI payload, or None.

    Possible values: "live", "over", "freezetime", "warmup", etc.
    "over" means the round-result presentation is active; "freezetime" means the
    next round's buy phase has started.  Only the latter is a safe hard stop for a
    round compilation that deliberately keeps a post-round tail.
    """
    try:
        from ...gsi_ready import gsi_status
        status = gsi_status()
        payload = status.get("last_payload") if isinstance(status, dict) else None
        if not isinstance(payload, dict) or not payload:
            return None
        round_obj = payload.get("round")
        if not isinstance(round_obj, dict):
            return None
        phase = round_obj.get("phase")
        return str(phase).lower() if phase is not None else None
    except Exception:
        return None


async def _record_until_tick(
    segment: RecordingSegment,
    tick_rate: float,
    abort_event: Optional[asyncio.Event] = None,
    *,
    overhead_sec: float = 0.0,
) -> str:
    """
    Wait until the demo reaches segment.end_tick, then return "done".
    Checks abort_event every second so the recording can be interrupted mid-sleep.

    overhead_sec: net ticks already consumed relative to start_tick.
      = spec_elapsed - pre_roll_sec
      Positive → demo is ahead of start_tick → recording window shrinks.
      Negative → demo is behind start_tick → recording window grows.
    """
    base_duration = (segment.end_tick - segment.start_tick) / tick_rate
    duration_sec = max(0.1, base_duration - overhead_sec)
    logger.debug(
        "[RecordingV3] record_until_tick: base=%.2fs overhead=%.2fs sleeping=%.2fs",
        base_duration, overhead_sec, duration_sec,
    )
    elapsed = 0.0
    chunk = 1.0
    while elapsed < duration_sec:
        if abort_event and abort_event.is_set():
            logger.info(
                "[RecordingV3] record_until_tick: abort signalled at %.2fs / %.2fs",
                elapsed, duration_sec,
            )
            return "aborted"
        await asyncio.sleep(min(chunk, duration_sec - elapsed))
        elapsed += chunk
    return "done"


async def _record_until_tick_round_segment(
    segment: RecordingSegment,
    tick_rate: float,
    abort_event: Optional[asyncio.Event],
    warnings: list[str],
) -> str:
    """
    Round-segment tick watcher: stops OBS as soon as the demo reaches segment.end_tick.

    Stop conditions (first to fire wins):
      1. GSI round.phase == "freezetime" — demo entered the next round's buy phase.
      2. GSI map.round > target_round outside phase "over" — demo entered the next round.
      3. Wall-clock estimated tick >= effective_end_tick.
      4. Hard deadline (full duration + 10 s grace).

    effective_end_tick: for alive-round segments (no target_death_tick in metadata)
    the wall-clock bound is additionally capped at next_round_start_tick from
    segment metadata, so a mis-planned end_tick can never cause the executor to
    record into the next round.
    """
    target_round: Optional[int] = segment.round
    end_tick = segment.end_tick
    start_tick = segment.start_tick
    seg_idx = segment.segment_index
    meta = segment.metadata or {}

    # Defensive cap for alive-round segments: never let the wall-clock estimate run past
    # next_round_start_tick - _ALIVE_END_GUARD_TICKS (the planner's alive-round end guard).
    # The planner already bakes this guard into end_tick, so under normal circumstances
    # end_tick < meta_next_round_start - guard and the min() is a no-op.  This cap exists
    # as a secondary safety net in case a stale plan or edge case bypasses the planner guard.
    # Must mirror round_pov_planner._ALIVE_END_GUARD_SEC = 0.5 s.
    _ALIVE_END_GUARD_TICKS = int(0.5 * tick_rate)
    meta_death_tick = meta.get("target_death_tick")
    meta_next_round_start = meta.get("next_round_start_tick")
    if meta_death_tick is None and meta_next_round_start is not None:
        effective_end_tick = min(end_tick, int(meta_next_round_start) - _ALIVE_END_GUARD_TICKS)
        if effective_end_tick != end_tick:
            logger.info(
                "[RecordingV3][TickWatcher] segment=%d capping end_tick %d → %d "
                "(next_round_start_tick %d - guard %d ticks)",
                seg_idx, end_tick, effective_end_tick, int(meta_next_round_start), _ALIVE_END_GUARD_TICKS,
            )
    else:
        effective_end_tick = end_tick

    base_duration = max(0.1, (effective_end_tick - start_tick) / tick_rate)
    # Hard deadline: full duration + 10 s grace so a stalled GSI can't block forever.
    hard_deadline = time.monotonic() + base_duration + 10.0

    gsi_seen = False
    gsi_unavailable_warned = False
    # Phase guard: only fires AFTER the round goes "live" for the first time.
    # This prevents a false stop during the pre-roll freeze window that starts
    # before freeze_end_tick — at that point GSI still reports "freezetime" for
    # the target round, which must not be misread as "the round just ended".
    phase_guard_armed = False
    poll_count = 0
    # Computed once: used by both the phase guard and the round guard below.
    is_alive_round = meta_death_tick is None
    # Final-round alive player: after the match-winning kill, CS2/GSI may emit
    # "freezetime" (end-game screen transition) and/or advance map.round beyond
    # target_round. Neither signal represents a real next round, so both GSI-based
    # stop conditions are disabled here — wall-clock timing takes over instead.
    is_final_alive = segment.is_final_round and is_alive_round
    t0 = time.monotonic()

    logger.info(
        "[RecordingV3][TickWatcher] segment=%d start=%d end=%d effective_end=%d "
        "duration=%.2fs round=%s",
        seg_idx, start_tick, end_tick, effective_end_tick, base_duration, target_round,
    )

    while True:
        if abort_event and abort_event.is_set():
            logger.info(
                "[RecordingV3][TickWatcher] segment=%d abort signalled", seg_idx,
            )
            return "aborted"

        await asyncio.sleep(_TICK_WATCHER_POLL_SEC)
        poll_count += 1
        elapsed = time.monotonic() - t0
        estimated_tick = start_tick + int(elapsed * tick_rate)

        if poll_count % _TICK_WATCHER_LOG_EVERY == 0:
            logger.info(
                "[RecordingV3][TickWatcher] segment=%d current_tick=%d target_end=%d elapsed=%.1fs phase_armed=%s",
                seg_idx, estimated_tick, effective_end_tick, elapsed, phase_guard_armed,
            )

        # GSI phase guard — two-phase approach:
        #   1. Arm once we see "live" (round is in active play).
        #   2. Fire on a phase that signals the recording window has closed:
        #      - Alive rounds (no target_death_tick): only stop on "freezetime",
        #        which corresponds to next_round_start_tick.  "over" fires too
        #        early (round-end scoreboard) and must be skipped so the round-end
        #        screen is included in the clip.
        #      - Death rounds: stop on either "over" or "freezetime" (existing
        #        behaviour) since the window ends shortly after the player dies.
        # This prevents a false stop when the demo seeked into the pre-roll freeze
        # window and GSI still reports "freezetime" for the current round.
        gsi_phase = _get_gsi_round_phase()
        if gsi_phase == "live" and not phase_guard_armed:
            phase_guard_armed = True
            logger.info(
                "[RecordingV3][TickWatcher] segment=%d phase guard armed at estimated_tick=%d",
                seg_idx, estimated_tick,
            )
        elif phase_guard_armed:
            # is_final_alive: disable GSI phase stop — see comment above t0.
            if not is_final_alive:
                # Both alive and death rounds stop only on "freezetime":
                # - Alive rounds: "over" fires during the round-end scoreboard, which
                #   we want to include in the clip; "freezetime" = next_round_start_tick.
                # - Death rounds: "over" fires almost immediately after the kill, which
                #   would cut the clip before round_death_post_sec elapses. The wall-clock
                #   timer (effective_end_tick = death_tick + post_sec) handles the cutoff;
                #   "freezetime" is only the safety net against drifting into the next freeze.
                stop_phases = ("freezetime",)
                if gsi_phase in stop_phases:
                    logger.info(
                        "[RecordingV3][TickWatcher] segment=%d GSI round.phase=%s at estimated_tick=%d; "
                        "stopping OBS",
                        seg_idx, gsi_phase, estimated_tick,
                    )
                    return "done"

        # GSI round guard: fire as soon as the demo has entered a later round.
        # Some GSI payloads increment map.round while phase is still "over".  That is
        # the result presentation we intentionally retain, not the next playable
        # round, so defer to the planned tick tail until freezetime arrives.
        # Skip for final-round alive player — map.round may transiently exceed
        # target_round during the end-game transition and must not stop recording.
        gsi_round = _get_gsi_current_round()
        if gsi_round is not None:
            gsi_seen = True
            if target_round is not None and gsi_round > target_round:
                if is_final_alive:
                    logger.info(
                        "[RecordingV3][TickWatcher] segment=%d final_round_alive: "
                        "ignoring GSI round advance to %d (end-game transition)",
                        seg_idx, gsi_round,
                    )
                elif gsi_phase == "over":
                    logger.info(
                        "[RecordingV3][TickWatcher] segment=%d ignoring GSI round advance "
                        "to %d while phase=over; preserving post-round tail",
                        seg_idx, gsi_round,
                    )
                else:
                    logger.info(
                        "[RecordingV3][TickWatcher] segment=%d GSI round advanced to %d > target %d "
                        "at estimated_tick=%d; stopping OBS",
                        seg_idx, gsi_round, target_round, estimated_tick,
                    )
                    return "done"
        else:
            if not gsi_seen and not gsi_unavailable_warned and elapsed > 5.0:
                # GSI has been silent for 5 s since recording started.
                msg = (
                    f"segment {seg_idx}: round_segment_requires_current_tick — "
                    "GSI silent; using wall-clock tick estimate (may drift during freeze/pause)"
                )
                warnings.append(msg)
                logger.warning("[RecordingV3][TickWatcher] %s", msg)
                gsi_unavailable_warned = True

        # Wall-clock tick estimate: stop when estimated demo tick reaches effective end.
        if estimated_tick >= effective_end_tick:
            logger.info(
                "[RecordingV3][TickWatcher] segment=%d current_tick=%d target_end=%d; "
                "reached end_tick; stopping OBS",
                seg_idx, estimated_tick, effective_end_tick,
            )
            return "done"

        # Hard deadline guard.
        if time.monotonic() >= hard_deadline:
            logger.warning(
                "[RecordingV3][TickWatcher] segment=%d hard deadline exceeded; stopping OBS",
                seg_idx,
            )
            return "done"


@dataclass
class SegmentResult:
    segment_index: int
    status: str  # "ok" | "seek_failed" | "spec_failed" | "skipped" | "silent_resume_failed"
    start_tick: int
    end_tick: int
    perspective: str
    output_path: Optional[str] = None
    error: Optional[str] = None


@dataclass
class ExecutionResult:
    request_id: str
    output_path: Optional[str] = None
    segment_results: list[SegmentResult] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    success: bool = False
    error: Optional[str] = None
    # Timing and OBS output info — used by obs_director for post-recording rename
    recording_started_at: Optional[float] = None   # wall time just before first StartRecord
    recording_stopped_at: Optional[float] = None   # wall time just after last StopRecord
    obs_record_directory: Optional[str] = None     # OBS output directory (from GetRecordDirectory)
    # Kill anchors converted to seconds inside the finished file (LiteCut kill axis)
    kill_markers: list[dict] = field(default_factory=list)


async def _spec_by_slot_with_retry(
    base_slot: Optional[int],
    player_name: str,
    target_steamid64: str,
    result_warnings: list,
    segment_index: int,
    *,
    reprepare: Optional[Callable[[], Awaitable[None]]] = None,
) -> bool:
    """Select the verified controller; retry that same slot after delayed GSI.

    A real controller is never platform-adjusted or incremented. Missing identity
    and silent GSI are failures, not permission to record an unverified POV.
    """
    if base_slot is None or not target_steamid64:
        result_warnings.append(f"segment {segment_index}: spec verify failed: missing controller/SteamID")
        return False

    for attempt, checks in enumerate((5, 11)):
        logger.info(
            "[RecordingV3] spec_by_slot %d (Demo controller, attempt=%d) for %r steamid=%s",
            base_slot, attempt + 1, player_name, target_steamid64,
        )
        sent_at = await spec_by_slot(base_slot)
        if sent_at is None:
            reason = "selection command not delivered"
            logger.warning("[RecordingV3] segment=%d slot=%d attempt=%d: %s",
                           segment_index, base_slot, attempt + 1, reason)
            if attempt == 0:
                await asyncio.sleep(0.3)
            continue
        verified = await verify_spec_target(
            target_steamid64, since=sent_at, max_retries=checks,
        )
        if verified is True:
            logger.info("[RecordingV3] fresh player confirmed segment=%d slot=%d attempt=%d wait=%.2fs",
                        segment_index, base_slot, attempt + 1, time.monotonic() - sent_at)
            return True
        if attempt == 0 and reprepare is not None:
            # A missed selection may have played beyond the verified body.
            # Return to the checked preroll before retrying the same controller.
            await reprepare()
        reason = "no fresh player feedback" if verified is None else "different player observed"
        logger.warning("[RecordingV3] segment=%d slot=%d attempt=%d: %s",
                       segment_index, base_slot, attempt + 1, reason)
    result_warnings.append(f"segment {segment_index}: spec verify failed: {reason}")
    logger.error(
        "[RecordingV3] controller %d could not be verified for %r steamid=%s",
        base_slot, player_name, target_steamid64,
    )
    return False


class RecordingExecutor:
    def __init__(
        self,
        obs_client: OBSClient,
        abort_event: Optional[asyncio.Event] = None,
        fade_controller: Optional[OBSFadeController] = None,
        post_spec_console_lines: Optional[list[str]] = None,
        panorama_control: Optional[PanoramaControlBridge] = None,
    ):
        # Borrowed for the whole queue. The director/API closes it in its finally block.
        self._obs = obs_client
        self._abort_event = abort_event
        self._fade: Optional[OBSFadeController] = fade_controller
        # 本次实际 warmup 命令中需在每片段 spec_player 锁定后补注入的白名单子集。
        self._post_spec_console_lines: list[str] = list(post_spec_console_lines or [])
        self._panorama_control = panorama_control
        # Keep recording ownership through every request and final cleanup in this executor.
        self._ctrl = OBSRecordingController(obs_client.config, obs_client)
        # Tracks whether OBS program output is currently on the black scene.
        # Persists across execute() calls so the next clip skips a redundant
        # fade_to_black() when OBS was already left on black by the previous stop.
        self._obs_on_black: bool = False

    async def stop_owned_recording(self) -> bool:
        return await self._ctrl.force_stop_recording()

    def _is_aborted(self) -> bool:
        return self._abort_event is not None and self._abort_event.is_set()

    async def _resume_demo_for_capture(self) -> bool:
        # Never open the console during capture. Retry only an undelivered
        # playback key, not an OBS command or a Panorama acknowledgement.
        if await demo_resume_silent_strict():
            return True
        await asyncio.sleep(0.15)
        return not self._is_aborted() and await demo_resume_silent_strict()

    async def _stop_obs_and_console_pause(self, is_last: bool) -> Optional[str]:
        """
        End-of-segment boundary: concurrently send demo_pause_silent_strict + OBS
        PauseRecord/StopRecord, then fall back to console demo_pause if the key tap
        failed (safe because OBS is confirmed paused/stopped at that point).

        Returns:
          - outputPath (str or None) when is_last=True
          - None when is_last=False (pause case)
        Raises before any console input when OBS cannot confirm the boundary.
        """
        # Fade to black before OBS pause — only between segments, not at the final stop.
        # The very start and end of the recording use a hard cut to avoid audio fade-in/out
        # artifacts on the global Desktop Audio track during the OBS scene transition.
        if self._fade is not None and not is_last:
            ok = await self._fade.fade_to_black()
            if not ok:
                logger.warning("[RecordingV3] fade_to_black failed at segment boundary; hard-cut")
            else:
                self._obs_on_black = True

        if is_last:
            silent_result, obs_result = await asyncio.gather(
                demo_pause_silent_strict(),
                self._ctrl.stop_record_safe(),
                return_exceptions=True,
            )
            output_path: Optional[str] = None
            if isinstance(obs_result, asyncio.CancelledError):
                raise obs_result
            if isinstance(obs_result, Exception):
                raise OBSControlError(f"StopRecord failed: {obs_result}") from obs_result
            else:
                output_path = obs_result

        else:
            silent_result, pause_result = await asyncio.gather(
                demo_pause_silent_strict(),
                self._ctrl.pause_record_safe(),
                return_exceptions=True,
            )
            if isinstance(pause_result, asyncio.CancelledError):
                raise pause_result
            if isinstance(pause_result, Exception):
                raise OBSControlError(f"PauseRecord failed: {pause_result}") from pause_result

            if pause_result == "fallback_stopped":
                # PauseRecord fell back to StopRecord — no more segments can resume.
                self._obs_force_stopped = True
                raise OBSControlError("PauseRecord unconfirmed; recording stopped between segments")
            output_path = None

        # Console fallback for demo pause — only AFTER OBS is confirmed paused/stopped.
        if isinstance(silent_result, Exception) or not silent_result:
            logger.warning(
                "[RecordingV3] demo_pause_silent_strict failed; using console demo_pause "
                "(OBS is now paused/stopped — safe to use console)"
            )
            await demo_pause()

        return output_path if is_last else None

    async def _execute_panorama(self, plan: RecordingPlan) -> ExecutionResult:
        """Execute one plan while Panorama owns all demo state and boundaries."""
        bridge = self._panorama_control
        if bridge is None:
            raise RuntimeError("Panorama controller bridge is missing")

        result = ExecutionResult(request_id=plan.request_id)
        active_segments = [segment for segment in plan.segments if not segment.disabled]
        self._obs_force_stopped = False
        try:
            obs_dir = await asyncio.to_thread(self._obs.get_record_directory)
            if obs_dir:
                result.obs_record_directory = obs_dir
        except Exception as exc:
            logger.warning("[RecordingV3][Panorama] record directory unavailable: %s", exc)

        if not active_segments:
            result.success = True
            result.warnings.extend(plan.warnings)
            return result

        logger.info(
            "[RecordingV3][Panorama] execute %d segment(s) for %s",
            len(active_segments),
            plan.request_id,
        )
        obs_recording_started = False
        final_output_path: Optional[str] = None
        kill_timeline = KillMarkerTimeline(plan.tick_rate)

        for index, segment in enumerate(active_segments):
            is_last = index == len(active_segments) - 1
            operation_id = str(segment.metadata.get("panorama_operation_id") or "")
            if not operation_id:
                result.error = "Panorama operation id is missing"
                break
            segment_record_t0: Optional[float] = None
            try:
                ready = await bridge.wait_for(
                    "READY",
                    operation_id=operation_id,
                    timeout_sec=45.0,
                )
                if abs(int(ready.tick) - int(segment.start_tick)) > 4:
                    raise PanoramaControlError(
                        f"Panorama READY tick {ready.tick} does not match {segment.start_tick}"
                    )
                body_timeline = segment.metadata.get("obs_body_timeline")
                if body_timeline:
                    from ..obs_observer import expected_body
                    body = expected_body(body_timeline, int(ready.tick)) or body_timeline[0]
                    if (not body or not body["pawn"] or ready.observer_mode != 2
                            or ready.observer_pawn != body["pawn"]):
                        raise PanoramaControlError("OBS READY 未确认目标身体，无法开始 BOT 接管录制")
                elif segment.target_steamid64 and ready.xuid != str(segment.target_steamid64):
                    raise PanoramaControlError(
                        f"Panorama READY XUID {ready.xuid!r} does not match target "
                        f"{segment.target_steamid64!r}"
                    )

                elif segment.metadata.get("obs_controller_pawn") and (
                    ready.observer_mode != 2 or ready.observer_pawn != segment.metadata["obs_controller_pawn"]
                ):
                    raise PanoramaControlError("OBS READY 观战身体与录制起点不符，已停止录制")

                if not obs_recording_started:
                    result.recording_started_at = time.time()
                    await self._ctrl.start_record_safe()
                    obs_record_mono = time.monotonic()
                    obs_recording_started = True
                    self._obs_on_black = False
                else:
                    if self._fade is not None:
                        await self._fade.prime_fade_to_game()
                    await self._ctrl.resume_record_safe()
                    obs_record_mono = time.monotonic()

                resume_ok = await demo_resume_silent_strict()
                if resume_ok is not True:
                    raise PanoramaControlError("silent start acknowledgement was not delivered")

                started = await bridge.wait_for(
                    "STARTED",
                    operation_id=operation_id,
                    timeout_sec=3.0,
                )
                demo_resume_mono = started.received_monotonic
                if self._fade is not None and index > 0:
                    fade_ok = await self._fade.execute_primed_fade_to_game()
                    if not fade_ok:
                        logger.warning(
                            "[RecordingV3][Panorama] fade_to_game failed; using hard cut"
                        )
                self._obs_on_black = False

                segment_record_t0 = obs_record_mono
                kill_timeline.open_segment(
                    segment,
                    overhead_sec=0.0,
                    lead_in_sec=max(0.0, demo_resume_mono - obs_record_mono),
                )

                expected_duration = max(
                    0.1,
                    (segment.end_tick - segment.start_tick) / max(1.0, plan.tick_rate),
                )
                ended = await bridge.wait_for(
                    "ENDED",
                    operation_id=operation_id,
                    timeout_sec=expected_duration + 30.0,
                )
                if abs(int(ended.tick) - int(segment.end_tick)) > 4:
                    result.warnings.append(
                        f"segment {segment.segment_index}: Panorama ended at tick "
                        f"{ended.tick}, expected {segment.end_tick}"
                    )

                if self._fade is not None and not is_last:
                    fade_ok = await self._fade.fade_to_black()
                    if fade_ok:
                        self._obs_on_black = True
                if is_last:
                    final_output_path = await self._ctrl.stop_record_safe()
                    result.recording_stopped_at = time.time()
                    obs_recording_started = False
                else:
                    pause_result = await self._ctrl.pause_record_safe()
                    if pause_result == "fallback_stopped":
                        self._obs_force_stopped = True
                        raise OBSControlError("OBS pause fell back to stop")

                kill_timeline.close_segment(time.monotonic() - segment_record_t0)
                segment_record_t0 = None

                # In await_advance the same silent key is an acknowledgement,
                # not playback: Panorama immediately pauses and prepares the
                # next preloaded operation while OBS is already inactive.
                advance_ok = await demo_resume_silent_strict()
                if advance_ok is not True:
                    raise PanoramaControlError("silent advance acknowledgement was not delivered")

                result.segment_results.append(SegmentResult(
                    segment_index=segment.segment_index,
                    status="ok",
                    start_tick=segment.start_tick,
                    end_tick=segment.end_tick,
                    perspective=segment.perspective,
                    output_path=final_output_path if is_last else None,
                ))
            except PanoramaControlAborted:
                if segment_record_t0 is not None:
                    kill_timeline.close_segment(time.monotonic() - segment_record_t0)
                if obs_recording_started:
                    await asyncio.gather(
                        demo_pause_silent_strict(),
                        self._ctrl.stop_record_safe(),
                        return_exceptions=True,
                    )
                    obs_recording_started = False
                result.segment_results.append(SegmentResult(
                    segment_index=segment.segment_index,
                    status="skipped",
                    start_tick=segment.start_tick,
                    end_tick=segment.end_tick,
                    perspective=segment.perspective,
                    error="aborted",
                ))
                result.error = "aborted"
                break
            except Exception as exc:
                logger.error(
                    "[RecordingV3][Panorama] segment %d failed: %s",
                    segment.segment_index,
                    exc,
                )
                if segment_record_t0 is not None:
                    kill_timeline.close_segment(
                        time.monotonic() - segment_record_t0,
                        keep_markers=False,
                    )
                if obs_recording_started:
                    await asyncio.gather(
                        demo_pause_silent_strict(),
                        self._ctrl.stop_record_safe(),
                        return_exceptions=True,
                    )
                    obs_recording_started = False
                result.segment_results.append(SegmentResult(
                    segment_index=segment.segment_index,
                    status="skipped",
                    start_tick=segment.start_tick,
                    end_tick=segment.end_tick,
                    perspective=segment.perspective,
                    error=str(exc),
                ))
                result.error = str(exc)
                break

        if obs_recording_started:
            try:
                final_output_path = await self._ctrl.stop_record_safe()
            except Exception:
                await self._ctrl.force_stop_recording()
        result.output_path = final_output_path
        result.kill_markers = kill_timeline.markers
        if result.error == "aborted" or self._is_aborted():
            result.success = False
            result.error = "aborted"
        else:
            result.success = not result.error and len(result.segment_results) == len(active_segments)
        if result.success and not result.output_path:
            result.success = False
            result.error = "OBS stopped without a confirmed output path"
        result.warnings.extend(plan.warnings)
        return result

    async def execute(self, plan: RecordingPlan) -> ExecutionResult:
        if self._panorama_control is not None:
            return await self._execute_panorama(plan)
        result = ExecutionResult(request_id=plan.request_id)
        active_segments = [s for s in plan.segments if not s.disabled]

        if any(s.metadata.get("obs_body_timeline") for s in active_segments):
            result.error = "OBS BOT 接管录制需要 Panorama 身体校验，不能使用旧版选人流程"
            return result

        self._obs_force_stopped = False  # set True when pause_record_safe fallback-stops

        # Fetch OBS record directory now, while obs_client is connected.
        # This is used by obs_director for file scan / rename after recording ends.
        try:
            obs_dir = await asyncio.to_thread(self._obs.get_record_directory)
            if obs_dir:
                result.obs_record_directory = obs_dir
                logger.info("[RecordingV3] OBS record directory: %s", obs_dir)
            else:
                logger.warning("[RecordingV3] OBS record directory not available (GetRecordDirectory returned None)")
        except Exception as _dir_e:
            logger.warning("[RecordingV3] get_record_directory failed: %s", _dir_e)

        logger.info(
            "[RecordingV3] execute: %d active segment(s) for request %s",
            len(active_segments), plan.request_id,
        )
        for s in active_segments:
            logger.info(
                "[RecordingV3]   seg %d: perspective=%s player=%r steamid=%s "
                "ticks=%d-%d final_round=%s",
                s.segment_index, s.perspective, s.target_player_name,
                s.target_steamid64 or "(empty)", s.start_tick, s.end_tick, s.is_final_round,
            )

        if not active_segments:
            result.warnings.append("No active segments to record")
            result.success = True
            return result

        obs_recording_started = False
        final_output_path: Optional[str] = None
        # Kill axis: accumulates each segment's real recorded length so kill anchors
        # can be expressed as seconds inside the single jump-cut output file.
        kill_timeline = KillMarkerTimeline(plan.tick_rate)
        segment_record_t0: Optional[float] = None

        for i, segment in enumerate(active_segments):
            if self._is_aborted():
                logger.info("[RecordingV3] abort signalled before segment %d; stopping", segment.segment_index)
                break

            # If a mid-sequence fallback StopRecord occurred, no further segments can resume.
            if self._obs_force_stopped:
                logger.warning(
                    "[RecordingV3] skipping segment %d: OBS was force-stopped mid-sequence",
                    segment.segment_index,
                )
                result.warnings.append(
                    f"segment {segment.segment_index}: skipped — OBS force-stopped mid-sequence"
                )
                break

            is_last = (i == len(active_segments) - 1)

            # ── 1. Seek ──────────────────────────────────────────────────────
            # OBS is paused/stopped at this point — console commands are safe.
            #
            # prepare_seek_tick: always 5 s before start_tick so that spec_player /
            # GSI-verify run in the prepare window, not the recording window.
            #
            # If a planner set an earlier safe_seek_tick (for example, round
            # freeze-end), preserve that timing intent.
            seek_tick = segment.metadata.get("obs_prepare_tick", obs_prepare_tick(segment, plan.tick_rate))

            logger.info(
                "[RecordingV3] prepare_seek segment %d  prepare_tick=%d  start_tick=%d  preroll=%.2fs",
                segment.segment_index, seek_tick, segment.start_tick,
                (segment.start_tick - seek_tick) / plan.tick_rate,
            )

            try:
                seek_ready = await gototick(seek_tick)
                if not seek_ready and not (segment.target_steamid64 or segment.target_player_name):
                    raise DemoSeekError("gototick: no fresh demo world")
            except DemoSeekError as e:
                result.segment_results.append(SegmentResult(
                    segment_index=segment.segment_index,
                    status="seek_failed",
                    start_tick=segment.start_tick,
                    end_tick=segment.end_tick,
                    perspective=segment.perspective,
                    error=str(e),
                ))
                if segment.perspective != Perspective.victim:
                    result.error = str(e)
                    break
                continue

            # Pre-roll duration: ticks between seek_tick and start_tick.
            pre_roll_sec = max(0.0, (segment.start_tick - seek_tick) / plan.tick_rate)

            try:
                if self._is_aborted():
                    break
                # ── 2. Resume demo so spec_player and GSI work ──────────────
                # OBS is paused/stopped — console is safe here.
                if not await demo_resume():
                    raise DemoSeekError("demo_resume command not delivered")

                # Everything below runs while the demo is playing.  Keep one timer
                # around the entire prepare phase, not just spec verification: the
                # voice/post-spec console injections also consume demo ticks.
                prepare_t0 = time.monotonic()
                spec_elapsed = 0.0
                spec_ok = None
                if segment.target_steamid64 or segment.target_player_name:
                    async def reprepare():
                        nonlocal prepare_t0
                        await gototick(seek_tick)
                        if not await demo_resume():
                            raise DemoSeekError("demo_resume command not delivered on selection retry")
                        prepare_t0 = time.monotonic()

                    spec_t0 = time.monotonic()
                    spec_ok = await _spec_by_slot_with_retry(
                        base_slot=obs_spec_slot(segment, plan.demo_path),
                        player_name=segment.target_player_name,
                        target_steamid64=segment.target_steamid64,
                        result_warnings=result.warnings,
                        segment_index=segment.segment_index,
                        reprepare=reprepare if segment.metadata.get("obs_controller_pawn") else None,
                    )
                    spec_elapsed = time.monotonic() - max(spec_t0, prepare_t0)

                    if spec_ok is not False and self._post_spec_console_lines:
                        try:
                            await asyncio.to_thread(
                                inject_console_sequence, list(self._post_spec_console_lines)
                            )
                        except Exception as _e:
                            logger.warning(
                                "[RecordingV3] post-spec console inject failed: %s", _e
                            )

                    if spec_ok is False:
                        logger.error(
                            "[RecordingV3] spec failed for %s (steamid=%s) perspective=%s",
                            segment.target_player_name, segment.target_steamid64,
                            segment.perspective,
                        )
                        await demo_pause()
                        result.segment_results.append(SegmentResult(
                            segment_index=segment.segment_index,
                            status="spec_failed",
                            start_tick=segment.start_tick,
                            end_tick=segment.end_tick,
                            perspective=segment.perspective,
                            error=result.warnings[-1],
                        ))
                        if segment.perspective == Perspective.victim:
                            result.warnings.append(
                                f"segment {segment.segment_index}: victim POV spec failed for "
                                f"{segment.target_player_name} — skipped, continuing"
                            )
                            continue
                        result.error = result.segment_results[-1].error
                        if obs_recording_started:
                            final_output_path = await self._ctrl.stop_record_safe()
                        result.output_path = final_output_path
                        result.success = False
                        result.warnings.extend(plan.warnings)
                        return result

                if self._is_aborted():
                    break
                if segment.voice_listen_mask is not None:
                    await _inject_voice_listen_mask(segment.voice_listen_mask)

                # ── 3. Sync to start_tick, then pause ───────────────────────
                # spec_player / GSI-verify run while the demo plays in the prepare window.
                # Slow spec (common on the first segment) can overshoot start_tick; wall-clock
                # sleep cannot rewind — re-seek and re-spec so killer POV is not missed.
                prepare_elapsed_sec = time.monotonic() - prepare_t0
                tick_resynced = False
                record_overhead_sec, remaining_wait, needs_resync = _resolve_prepare_timing(
                    pre_roll_sec, prepare_elapsed_sec
                )
                overshoot_sec = record_overhead_sec
                if needs_resync:
                    logger.info(
                        "[RecordingV3] spec overshot start by %.2fs; resyncing to start_tick=%d",
                        overshoot_sec, segment.start_tick,
                    )
                    try:
                        seek_ready = await gototick(segment.start_tick)
                        if not seek_ready and not (segment.target_steamid64 or segment.target_player_name):
                            raise DemoSeekError("gototick: no fresh demo world on resync")
                    except DemoSeekError as e:
                        result.segment_results.append(SegmentResult(
                            segment_index=segment.segment_index,
                            status="seek_failed",
                            start_tick=segment.start_tick,
                            end_tick=segment.end_tick,
                            perspective=segment.perspective,
                            error=f"resync after spec overshoot: {e}",
                        ))
                        if segment.perspective != Perspective.victim:
                            result.error = str(e)
                            break
                        continue
                    tick_resynced = True
                    record_overhead_sec = 0.0
                    prepare_elapsed_sec = 0.0
                    spec_elapsed = 0.0
                    if segment.target_steamid64 or segment.target_player_name:
                        spec_ok = await _spec_by_slot_with_retry(
                            base_slot=obs_spec_slot(segment, plan.demo_path),
                            player_name=segment.target_player_name,
                            target_steamid64=segment.target_steamid64,
                            result_warnings=result.warnings,
                            segment_index=segment.segment_index,
                        )
                        if spec_ok is False:
                            logger.error(
                                "[RecordingV3] spec failed after resync for %s perspective=%s",
                                segment.target_player_name, segment.perspective,
                            )
                            await demo_pause()
                            result.segment_results.append(SegmentResult(
                                segment_index=segment.segment_index,
                                status="spec_failed",
                                start_tick=segment.start_tick,
                                end_tick=segment.end_tick,
                                perspective=segment.perspective,
                                error=result.warnings[-1],
                            ))
                            if segment.perspective == Perspective.victim:
                                result.warnings.append(
                                    f"segment {segment.segment_index}: victim POV spec failed after resync "
                                    f"for {segment.target_player_name} — skipped, continuing"
                                )
                                continue
                            result.error = result.segment_results[-1].error
                            if obs_recording_started:
                                final_output_path = await self._ctrl.stop_record_safe()
                            result.output_path = final_output_path
                            result.success = False
                            result.warnings.extend(plan.warnings)
                            return result
                    if segment.voice_listen_mask is not None:
                        await _inject_voice_listen_mask(segment.voice_listen_mask)

                logger.info(
                    "[RecordingV3] spec_elapsed=%.2fs prepare_elapsed=%.2fs "
                    "remaining_to_start=%.2fs resynced=%s overhead=%.2fs",
                    spec_elapsed, prepare_elapsed_sec, remaining_wait, tick_resynced, record_overhead_sec,
                )
                if remaining_wait > 0.05:
                    await asyncio.sleep(remaining_wait)

                # 优先用 KP_5 静默暂停（不打开控制台），避免控制台注入期间 demo 继续跑约
                # 300ms / 19 tick 导致录制起点偏移。KP_5 tap 约 50ms，overshoot < 2 tick。
                # 失败时降级到 console pause（仍需要 0.35s 等控制台动画关闭）。
                _silent_ok = await demo_pause_silent_attempt()
                if _silent_ok:
                    # 无控制台：只需等 CS2 处理完按键（通常 < 1 game tick = 15ms）
                    await asyncio.sleep(0.05)
                else:
                    if not await demo_pause():
                        raise DemoSeekError("demo_pause command not delivered")
                    # 等控制台关闭动画，防止 OBS 录到控制台画面
                    await asyncio.sleep(0.35)
                if self._is_aborted():
                    break
                logger.info("[RecordingV3] prepare complete; starting OBS")
                # ── 4. Start or Resume OBS recording ────────────────────────
                # The controller already confirms state. Avoid an extra status round trip.
                # Kill axis timestamps: obs_record_mono is video t=0 for this segment,
                # demo_resume_mono is when playback actually resumed inside it.
                obs_record_mono: Optional[float] = None
                demo_resume_mono: Optional[float] = None

                if not obs_recording_started:
                    logger.info(
                        "[RecordingV3] start_record segment %d (prepare_elapsed=%.2fs pre_roll=%.2fs remaining_wait=%.2fs)",
                        segment.segment_index, prepare_elapsed_sec, pre_roll_sec, remaining_wait,
                    )
                    result.recording_started_at = time.time()
                    # Hard cut at the very start of recording — no fade-in from black.
                    # Fade transitions are reserved for mid-clip segment boundaries only,
                    # so the global Desktop Audio track is never cross-faded at clip edges.
                    await self._ctrl.start_record_safe()
                    obs_record_mono = time.monotonic()
                    obs_recording_started = True
                    resume_ok = await self._resume_demo_for_capture()
                    demo_resume_mono = time.monotonic()
                    self._obs_on_black = False
                else:
                    logger.info(
                        "[RecordingV3] resume_record segment %d (prepare_elapsed=%.2fs pre_roll=%.2fs remaining_wait=%.2fs)",
                        segment.segment_index, prepare_elapsed_sec, pre_roll_sec, remaining_wait,
                    )
                    # Pre-warm the OBS connection before ResumeRecord so the
                    # scene switch adds no connection latency after the brief
                    # cursor/focus settle below. Without this, another ~100-300 ms
                    # of black-screen-with-audio would precede the fade.
                    if self._fade is not None:
                        await self._fade.prime_fade_to_game()
                    await self._ctrl.resume_record_safe()
                    obs_record_mono = time.monotonic()

                    # Resume the demo while OBS is still fully black. CS2 can
                    # render its in-game cursor for one frame while focus and
                    # playback settle; revealing the game concurrently with the
                    # key tap made that cursor flash visible.
                    resume_ok = await self._resume_demo_for_capture()
                    demo_resume_mono = time.monotonic()
                    if self._fade is not None and resume_ok:
                        # The silent resume settles for 50 ms. Start revealing
                        # the game only after that short cursor/focus window.
                        fade_ok = await self._fade.execute_primed_fade_to_game()
                        if not fade_ok:
                            logger.warning("[RecordingV3] fade_to_game after ResumeRecord failed; hard-cut")
                    elif self._fade is not None:
                        await self._fade.cancel_primed_fade_to_game()
                    if resume_ok:
                        self._obs_on_black = False

                segment_record_t0 = obs_record_mono if obs_record_mono is not None else time.monotonic()
                kill_timeline.open_segment(
                    segment,
                    overhead_sec=record_overhead_sec,
                    lead_in_sec=(
                        demo_resume_mono - obs_record_mono
                        if demo_resume_mono is not None and obs_record_mono is not None
                        else 0.0
                    ),
                )

                # ── 5. Handle demo_resume_silent_strict failure ───────────────
                # Strict: no console fallback — OBS is now recording.
                # If the key tap fails, abort this segment without console pollution.
                if not resume_ok:
                    logger.error(
                        "[RecordingV3] demo_resume_silent_strict FAILED for segment %d; "
                        "aborting segment to avoid blank recording",
                        segment.segment_index,
                    )
                    # OBS is recording a frozen frame — pause/stop it immediately.
                    if is_last:
                        final_output_path = await self._ctrl.stop_record_safe()
                    else:
                        pause_r = await self._ctrl.pause_record_safe()
                        if pause_r == "fallback_stopped":
                            self._obs_force_stopped = True
                    # After OBS is paused/stopped, console is safe again.
                    await demo_pause()
                    # The frozen frame reached the file, so the kill axis must still
                    # advance — but this segment holds no playback and thus no kills.
                    kill_timeline.close_segment(
                        time.monotonic() - segment_record_t0, keep_markers=False,
                    )
                    segment_record_t0 = None
                    result.segment_results.append(SegmentResult(
                        segment_index=segment.segment_index,
                        status="silent_resume_failed",
                        start_tick=segment.start_tick,
                        end_tick=segment.end_tick,
                        perspective=segment.perspective,
                        error="demo_resume_silent_strict failed — KP_6 tap not delivered",
                    ))
                    result.warnings.append(
                        f"segment {segment.segment_index}: silent_resume_failed — "
                        "KP_6 tap not delivered; segment skipped to avoid blank footage"
                    )
                    if self._obs_force_stopped or segment.perspective != Perspective.victim:
                        result.error = "demo_resume_silent_strict failed"
                        break
                    continue

                # ── 6. Wait until end_tick ────────────────────────────────
                # Round segments use the tick watcher (100ms poll + GSI round guard)
                # so they stop at the precise round boundary rather than relying on
                # a coarse 1-second wall-clock sleep.
                if segment.source_type == SourceType.round:
                    tick_result = await _record_until_tick_round_segment(
                        segment, plan.tick_rate, self._abort_event, result.warnings,
                    )
                else:
                    tick_result = await _record_until_tick(
                        segment,
                        plan.tick_rate,
                        self._abort_event,
                        overhead_sec=record_overhead_sec,
                    )

                if tick_result == "aborted":
                    logger.info("[RecordingV3] recording aborted during segment %d", segment.segment_index)
                    logger.info("[RecordingV3][ABORT] abort requested")

                    # Partial footage still reached the file, so keep the kill anchors
                    # that fall inside what was actually recorded.
                    kill_timeline.close_segment(time.monotonic() - segment_record_t0)

                    # Concurrent: silent pause + OBS stop (OBS is recording — no console).
                    # Console fallback happens after OBS confirms stopped (inside helper).
                    final_output_path = None
                    if is_last:
                        final_output_path = await self._stop_obs_and_console_pause(is_last=True)
                    else:
                        await self._stop_obs_and_console_pause(is_last=False)
                        await self._ctrl.force_stop_recording()

                    logger.info("[RecordingV3][ABORT] demo_pause sent and OBS stopped")
                    result.segment_results.append(SegmentResult(
                        segment_index=segment.segment_index,
                        status="skipped",
                        start_tick=segment.start_tick,
                        end_tick=segment.end_tick,
                        perspective=segment.perspective,
                        error="aborted",
                    ))
                    break

                # ── 7. End of segment: concurrent demo_pause_silent_strict + OBS ──
                # Both fire at the same time to minimise the window between
                # demo pausing and OBS pausing/stopping.
                # Console fallback (if key tap fails) happens AFTER OBS confirms paused/stopped.
                logger.info(
                    "[RecordingV3] end_segment %d (%s)",
                    segment.segment_index, "stop" if is_last else "pause",
                )
                obs_stop_path = await self._stop_obs_and_console_pause(is_last=is_last)
                # Measured after the boundary completes so the segment length includes
                # the fade-to-black that precedes a mid-clip PauseRecord.
                kill_timeline.close_segment(time.monotonic() - segment_record_t0)
                segment_record_t0 = None
                if is_last:
                    result.recording_stopped_at = time.time()
                    final_output_path = obs_stop_path

            except VoiceIsolationError as e:
                logger.error(
                    "Segment %d voice isolation failed: %s",
                    segment.segment_index,
                    e,
                )
                try:
                    await demo_pause()
                except Exception:
                    pass
                result.segment_results.append(SegmentResult(
                    segment_index=segment.segment_index,
                    status="voice_filter_failed",
                    start_tick=segment.start_tick,
                    end_tick=segment.end_tick,
                    perspective=segment.perspective,
                    error=str(e),
                ))
                result.error = f"voice isolation failed before recording: {e}"
                if obs_recording_started:
                    try:
                        final_output_path = await self._ctrl.stop_record_safe()
                    except Exception:
                        pass
                    obs_recording_started = False
                result.output_path = final_output_path
                result.success = False
                result.warnings.extend(plan.warnings)
                return result

            except Exception as e:
                # A failed confirmation can follow an accepted command. Stop
                # this file here, before another seek or ResumeRecord is sent.
                logger.error("Segment %d recording error: %s", segment.segment_index, e)
                if segment_record_t0 is not None:
                    kill_timeline.close_segment(
                        time.monotonic() - segment_record_t0, keep_markers=False,
                    )
                result.segment_results.append(SegmentResult(
                    segment_index=segment.segment_index,
                    status="skipped",
                    start_tick=segment.start_tick,
                    end_tick=segment.end_tick,
                    perspective=segment.perspective,
                    error=str(e),
                ))
                result.error = str(e) or "Recording interrupted"
                if self._fade is not None:
                    try:
                        await self._fade.cancel_primed_fade_to_game()
                    except Exception:
                        logger.warning("Failed to release primed OBS transition", exc_info=True)
                stopped = await self._ctrl.force_stop_recording()
                if stopped and result.recording_started_at is not None:
                    final_output_path = self._ctrl.confirmed_output_path
                obs_recording_started = False
                break

            result.segment_results.append(SegmentResult(
                segment_index=segment.segment_index,
                status="ok",
                start_tick=segment.start_tick,
                end_tick=segment.end_tick,
                perspective=segment.perspective,
                output_path=final_output_path if is_last else None,
            ))

        # Post-loop: force-stop if OBS was started but never stopped cleanly.
        if obs_recording_started and final_output_path is None and not self._obs_force_stopped:
            logger.warning("[RecordingV3] OBS still recording after all segments; force stopping")
            if await self._ctrl.force_stop_recording():
                final_output_path = self._ctrl.confirmed_output_path

        result.output_path = final_output_path
        result.kill_markers = kill_timeline.markers
        logger.info(
            "[RecordingV3] kill axis: %d marker(s) across %.2fs of recorded video",
            len(result.kill_markers), kill_timeline.accumulated_sec,
        )
        was_aborted = self._is_aborted() or any(
            str(item.error or "").strip().lower() == "aborted"
            for item in result.segment_results
        )
        if was_aborted:
            # Keep partial output_path information, but make the request-level
            # state unambiguous for the API and result modal.
            result.error = "aborted"
            result.success = False
        else:
            result.success = not result.error and any(r.status == "ok" for r in result.segment_results)
        if result.success and not result.output_path:
            result.success = False
            result.error = "OBS stopped without a confirmed output path"
        result.warnings.extend(plan.warnings)
        return result
