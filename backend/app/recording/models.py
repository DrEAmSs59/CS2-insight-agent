from enum import Enum
from typing import Any, Optional, Literal

from pydantic import BaseModel, Field, field_validator
from ..player_aliases import PlayerAliases
from ..recording_limits import MAX_EVENT_PREROLL_SECONDS, limit_event_preroll_seconds


class RequestType(str, Enum):
    highlight = "highlight"
    fail = "fail"
    timeline_kill = "timeline_kill"
    timeline_death = "timeline_death"
    kill_compilation = "kill_compilation"
    death_compilation = "death_compilation"
    round_compilation = "round_compilation"
    timeline_round = "timeline_round"


class SourceType(str, Enum):
    kill = "kill"
    death = "death"
    round = "round"
    defuse = "defuse"


class Perspective(str, Enum):
    killer = "killer"
    victim = "victim"
    main = "main"
    round = "round"


class EventType(str, Enum):
    kill = "kill"
    death = "death"


class DemoContext(BaseModel):
    demo_path: str
    demo_filename: str
    map_name: str
    tick_rate: float
    first_tick: int
    demo_end_tick: int
    final_round: int
    final_round_start_tick: int
    final_round_end_tick: int
    server_name: str = ""
    all_players: list = []


class TargetPlayer(BaseModel):
    name: str
    steamid64: str
    spec_slot: Optional[int] = None


class EventInfo(BaseModel):
    event_type: EventType
    tick: int
    round: int
    killer: TargetPlayer
    victim: TargetPlayer
    target_player: TargetPlayer
    perspective: Perspective
    # 解析侧击杀元数据（供 AI 导播判断受害者 POV 价值；合集可选）
    weapon: str = ""
    headshot: bool = False
    tags: list[str] = Field(default_factory=list)
    shots_to_kill: Optional[int] = None


class RoundInfo(BaseModel):
    round: int
    # Some demos begin during the first freeze phase. Its end is still precise.
    round_start_tick: Optional[int] = None
    round_end_tick: Optional[int] = None
    freeze_start_tick: Optional[int] = None
    freeze_end_tick: Optional[int] = None
    next_round_start_tick: Optional[int] = None
    next_round_freeze_start_tick: Optional[int] = None
    next_round_freeze_end_tick: Optional[int] = None
    target_death_tick: Optional[int] = None
    round_end_tick_reliable: bool = True


class RecordingOptions(BaseModel):
    posthumous_mode: Literal["skip", "victim"] = "skip"
    highlight_pre_sec: float = Field(default=3.0, ge=0, le=MAX_EVENT_PREROLL_SECONDS, allow_inf_nan=False)
    highlight_post_sec: float = 2.0
    kill_jump_cut_threshold_sec: float = 12.0
    timeline_kill_pre_sec: float = Field(default=3.0, ge=0, le=MAX_EVENT_PREROLL_SECONDS, allow_inf_nan=False)
    timeline_kill_post_sec: float = 2.0
    death_pre_sec: float = Field(default=3.0, ge=0, le=MAX_EVENT_PREROLL_SECONDS, allow_inf_nan=False)
    death_post_sec: float = 2.0
    kill_compilation_pre_sec: float = Field(default=2.0, ge=0, le=MAX_EVENT_PREROLL_SECONDS, allow_inf_nan=False)
    kill_compilation_post_sec: float = 1.5
    kill_compilation_jump_cut_threshold_sec: float = 10.0
    death_compilation_pre_sec: float = Field(default=2.0, ge=0, le=MAX_EVENT_PREROLL_SECONDS, allow_inf_nan=False)
    death_compilation_post_sec: float = 1.5
    death_compilation_merge_gap_sec: float = 2.0
    round_freeze_preroll_sec: float = Field(default=3.0, ge=3, le=10, allow_inf_nan=False)
    round_death_post_sec: float = Field(default=2.0, ge=2, le=5, allow_inf_nan=False)
    round_alive_post_sec: float = Field(default=3.0, ge=1, le=3, allow_inf_nan=False)
    enable_victim_pov: bool = False
    victim_pov_pre_sec: Optional[float] = None   # None = use highlight_pre_sec
    victim_pov_post_sec: float = 1.5
    # When True with enable_victim_pov: K→V per kill. When False: all killer segments then all victim (legacy).
    interleave_pov_pairs: bool = False
    group_victim_replays: bool = False
    group_killer_replays: bool = False
    enable_fail_killer_pov: bool = False
    fail_killer_pre_sec: float = 3.0
    fail_killer_post_sec: float = 2.0
    # Stop before the real PBDEMS2 EOF so CS2 cannot finish playback and
    # return to the main menu. This guard applies to every segment.
    demo_end_guard_sec: float = 1.5
    # Extra tail for the final round's clip so the match-deciding moment does
    # not cut abruptly. The generic demo EOF guard remains the final cap.
    final_round_extra_post_sec: float = 2.0
    obs_transition_enabled: Optional[bool] = None
    obs_transition_name: Optional[str] = None
    obs_transition_duration_ms: Optional[int] = None
    # LLM 导播大纲：合并击杀簇 + 精选受害者 POV（替代纯规则/全量 K→V）

    @field_validator("highlight_pre_sec", "timeline_kill_pre_sec", "death_pre_sec",
                     "kill_compilation_pre_sec", "death_compilation_pre_sec", mode="before")
    @classmethod
    def limit_legacy_event_preroll(cls, value):
        return limit_event_preroll_seconds(value)


class DefuseWindow(BaseModel):
    round: int
    start_tick: int
    end_tick: int


class SourceRef(BaseModel):
    defuse_window: DefuseWindow | None = None
    original_clip_id: Optional[str] = None
    context_tags: list[str] = []
    timeline_event_id: Optional[str] = None
    queue_item_id: Optional[str] = None
    group_id: Optional[str] = None


class RecordingRequestDTO(BaseModel):
    request_id: str
    request_type: RequestType
    source_type: SourceType
    demo: DemoContext
    target_player: TargetPlayer
    events: list[EventInfo] = []
    rounds: list[RoundInfo] = []
    options: RecordingOptions = RecordingOptions()
    source_ref: SourceRef = SourceRef()
    player_aliases: PlayerAliases = Field(default_factory=dict)


class RecordingSegment(BaseModel):
    segment_index: int
    source_type: SourceType
    start_tick: int
    end_tick: int
    anchor_ticks: list[int] = []
    round: Optional[int] = None
    target_player_name: str
    target_steamid64: str
    target_spec_slot: Optional[int] = None
    perspective: Perspective
    is_final_round: bool = False
    safe_seek_tick: int
    safe_end_tick: Optional[int] = None
    disabled: bool = False
    disabled_reason: Optional[str] = None
    metadata: dict = {}
    voice_listen_mask: Optional[int] = None
    voice_listen_mask_enemy: Optional[int] = None


class RecordingPlan(BaseModel):
    request_id: str
    request_type: RequestType
    demo_path: str
    tick_rate: float
    segments: list[RecordingSegment]
    warnings: list[str] = []
    disabled_segments: list[RecordingSegment] = []
    estimated_duration_sec: float = 0.0

    def model_post_init(self, __context: Any) -> None:
        active = [s for s in self.segments if not s.disabled]
        if active and self.tick_rate > 0:
            total_ticks = sum(s.end_tick - s.start_tick for s in active)
            self.estimated_duration_sec = total_ticks / self.tick_rate
