import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Optional

from ..models import RecordingPlan
from .obs_client import OBSClient
from .obs_recording_controller import OBSRecordingController, OBSControlError
from .obs_fade_controller import OBSFadeController
from .kill_markers import KillMarkerTimeline
from .panorama_control import (
    PanoramaControlAborted,
    PanoramaControlBridge,
    PanoramaControlError,
)

logger = logging.getLogger(__name__)


@dataclass
class SegmentResult:
    segment_index: int
    status: str  # "ok" or "skipped"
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


class RecordingExecutor:
    def __init__(
        self,
        obs_client: OBSClient,
        abort_event: Optional[asyncio.Event] = None,
        fade_controller: Optional[OBSFadeController] = None,
        panorama_control: Optional[PanoramaControlBridge] = None,
    ):
        # Borrowed for the whole queue. The director/API closes it in its finally block.
        self._obs = obs_client
        self._abort_event = abort_event
        self._fade: Optional[OBSFadeController] = fade_controller
        self._panorama_control = panorama_control
        # Keep recording ownership through every request and final cleanup in this executor.
        self._ctrl = OBSRecordingController(obs_client.config, obs_client)

    async def stop_owned_recording(self) -> bool:
        if self._fade is not None:
            try:
                await self._fade.cancel_primed_fade_to_game()
            except Exception:
                logger.warning("Failed to release primed OBS transition", exc_info=True)
        return await self._ctrl.force_stop_recording()

    def _is_aborted(self) -> bool:
        return self._abort_event is not None and self._abort_event.is_set()

    async def execute(self, plan: RecordingPlan) -> ExecutionResult:
        """Execute one plan while Panorama owns all demo state and boundaries."""
        result = ExecutionResult(request_id=plan.request_id)
        if self._is_aborted():
            result.error = "aborted"
            return result
        bridge = self._panorama_control
        if bridge is None:
            result.error = "Panorama controller bridge is missing"
            return result
        active_segments = [segment for segment in plan.segments if not segment.disabled]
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
                elif ready.observer_mode != 2:
                    raise PanoramaControlError("Panorama READY did not confirm first-person view")
                elif segment.target_steamid64 and ready.xuid != str(segment.target_steamid64):
                    raise PanoramaControlError(
                        f"Panorama READY XUID {ready.xuid!r} does not match target "
                        f"{segment.target_steamid64!r}"
                    )

                if not obs_recording_started:
                    result.recording_started_at = time.time()
                    await self._ctrl.start_record_safe()
                    obs_record_mono = time.monotonic()
                    obs_recording_started = True
                else:
                    if self._fade is not None:
                        await self._fade.prime_fade_to_game()
                    await self._ctrl.resume_record_safe()
                    obs_record_mono = time.monotonic()

                bridge.acknowledge(operation_id, "start")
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
                    await self._fade.fade_to_black()
                if is_last:
                    # A lost StopRecord reply must not trigger another StopRecord.
                    obs_recording_started = False
                    final_output_path = await self._ctrl.stop_record_safe()
                    result.recording_stopped_at = time.time()
                else:
                    pause_result = await self._ctrl.pause_record_safe()
                    if pause_result == "fallback_stopped":
                        obs_recording_started = False
                        raise OBSControlError("OBS pause fell back to stop")

                kill_timeline.close_segment(time.monotonic() - segment_record_t0)
                segment_record_t0 = None

                if bridge.is_final(operation_id):
                    await bridge.wait_for("COMPLETE", timeout_sec=5.0)
                else:
                    bridge.acknowledge(operation_id, "next")
                    await bridge.wait_for("ADVANCED", operation_id=operation_id, timeout_sec=5.0)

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
                    await asyncio.gather(self._ctrl.stop_record_safe(), return_exceptions=True)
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
                    await asyncio.gather(self._ctrl.stop_record_safe(), return_exceptions=True)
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
        bridge.clear_acknowledgement()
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
