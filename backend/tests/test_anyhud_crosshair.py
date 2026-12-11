"""Crosshair colors persist into the Free OBS executor using game commands."""
import pytest
from pydantic import ValidationError

from app.anyhud import AnyHudLayout, crosshair_commands
from app.env_utils import OBSConfig
from app.obs_director import OBSDirector, _filter_post_spec_console_lines
from app.obs_director import RecordingWarmupExtras


@pytest.mark.parametrize('preset,rgb', [
    ('white', (255, 255, 255)), ('green', (0, 255, 0)),
    ('cyan', (0, 255, 255)), ('yellow', (255, 255, 0)), ('none', (255, 255, 255)),
])
def test_presets_reach_obs_and_survive_queue_serialization(preset, rgb):
    layout = AnyHudLayout(version=2, crosshairPreset=preset)
    commands = crosshair_commands(layout)
    assert commands[:3] == ['cl_show_observer_crosshair 0', 'cl_observed_bot_crosshair 0', f'crosshair {0 if preset == "none" else 1}']
    assert commands[-3:] == [f'cl_crosshaircolor_{key} {value}' for key, value in zip('rgb', rgb)]
    expected = crosshair_commands(AnyHudLayout(version=2, crosshairPreset='white'))[:-3]
    if preset == 'none':
        expected = ['crosshair 0' if line == 'crosshair 1' else 'cl_crosshair_length 0' if line == 'cl_crosshair_length 8' else line for line in expected]
    assert commands[:-3] == expected
    warmup = RecordingWarmupExtras(anyhud=layout, console_cmds=('tv_nochat 1',))
    obs = OBSDirector(OBSConfig(), '')._recording_warmup_console_lines(warmup)
    assert all(command in obs for command in commands)
    assert _filter_post_spec_console_lines(commands) == commands
    from app.recording.api import QueueRecordingRequest
    job = QueueRecordingRequest(requests=[{"request_id":"anyhud","request_type":"highlight","source_type":"kill",
        "demo":{"demo_path":"sample.dem","demo_filename":"sample.dem","map_name":"de_dust2",
        "tick_rate":64,"first_tick":0,"demo_end_tick":1000,"final_round":1,"final_round_start_tick":0,"final_round_end_tick":1000},
        "target_player":{"name":"Player1","steamid64":"76561198000000000"}}],warmup={"anyhud":layout.model_dump()})
    restored = QueueRecordingRequest.model_validate_json(job.model_dump_json())
    assert RecordingWarmupExtras(**restored.warmup).anyhud.crosshairPreset == preset



@pytest.mark.parametrize('layout', [None, AnyHudLayout(version=2), AnyHudLayout(version=2, enabled=False, crosshairPreset='cyan')])
def test_unselected_or_disabled_layout_does_not_override_game_crosshair(layout):
    assert crosshair_commands(layout) == []
    assert not any('crosshair' in command for command in OBSDirector(OBSConfig(), '')._recording_warmup_console_lines(RecordingWarmupExtras(anyhud=layout)))


def test_unknown_preset_is_rejected():
    with pytest.raises(ValidationError):
        AnyHudLayout(version=2, crosshairPreset='red')


def test_manual_warmup_still_overrides_preset():
    warmup = RecordingWarmupExtras(anyhud=AnyHudLayout(version=2, crosshairPreset='white'))
    commands = OBSDirector(OBSConfig(), '', record_inject_console_lines='cl_crosshair_length 12')._recording_warmup_console_lines(warmup)
    assert [line for line in commands if line.startswith('cl_crosshair_length ')] == ['cl_crosshair_length 8', 'cl_crosshair_length 12']
