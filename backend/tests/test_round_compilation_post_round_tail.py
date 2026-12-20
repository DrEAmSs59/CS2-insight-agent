from backend.app.recording.executor.panorama_control import build_recording_control_payload
from backend.app.recording.models import (
    DemoContext,
    RecordingRequestDTO,
    RequestType,
    RoundInfo,
    SourceRef,
    SourceType,
    TargetPlayer,
)
from backend.app.recording.plan_builder import build_plan


TICK_RATE = 64.0
PLAYER = TargetPlayer(name="TestPlayer", steamid64="76561198012345678")


def _request(request_type: RequestType, round_info: RoundInfo) -> RecordingRequestDTO:
    return RecordingRequestDTO(
        request_id="round-tail-test",
        request_type=request_type,
        source_type=SourceType.round,
        demo=DemoContext(
            demo_path="/demo/test.dem",
            demo_filename="test.dem",
            map_name="de_dust2",
            tick_rate=TICK_RATE,
            first_tick=0,
            demo_end_tick=100_000,
            final_round=20,
            final_round_start_tick=90_000,
            final_round_end_tick=99_000,
        ),
        target_player=PLAYER,
        rounds=[round_info],
        source_ref=SourceRef(),
    )


def _round(
    *,
    round_end_tick: int = 30_000,
    next_round_start_tick: int = 30_400,
    target_death_tick: int | None = None,
) -> RoundInfo:
    return RoundInfo(
        round=5,
        round_start_tick=9_000,
        round_end_tick=round_end_tick,
        freeze_end_tick=10_000,
        next_round_start_tick=next_round_start_tick,
        target_death_tick=target_death_tick,
    )


def test_alive_round_compilation_keeps_three_second_result_tail():
    plan = build_plan(_request(RequestType.round_compilation, _round()))

    assert len(plan.segments) == 1
    assert plan.segments[0].end_tick == 30_000 + int(3.0 * TICK_RATE)
    assert plan.segments[0].metadata["end_reason"] == "round_end_post"


def test_alive_round_compilation_tail_stops_before_next_round():
    plan = build_plan(
        _request(
            RequestType.round_compilation,
            _round(next_round_start_tick=30_100),
        )
    )

    assert plan.segments[0].end_tick == 30_100 - int(0.5 * TICK_RATE)
    assert plan.segments[0].metadata["end_reason"] == "round_end_clamped_to_next_round_start"


def test_round_ending_death_keeps_death_post_tail():
    plan = build_plan(
        _request(
            RequestType.round_compilation,
            _round(target_death_tick=30_000),
        )
    )

    assert plan.segments[0].end_tick == 30_000 + int(2.0 * TICK_RATE)
    assert plan.segments[0].metadata["end_reason"] == "target_death_post"


def test_timeline_round_does_not_add_a_second_result_tail():
    plan = build_plan(_request(RequestType.timeline_round, _round()))

    assert plan.segments[0].end_tick == 30_000
    assert plan.segments[0].metadata["end_reason"] == "round_end"


def test_panorama_keeps_the_planned_tail_through_round_end():
    plan = build_plan(_request(RequestType.round_compilation, _round()))
    plan.segments[0].metadata["obs_controller_slot"] = 6
    control = build_recording_control_payload([plan], session_id="tail")
    assert control["segments"][0]["end_tick"] == 30_000 + int(3 * TICK_RATE)
