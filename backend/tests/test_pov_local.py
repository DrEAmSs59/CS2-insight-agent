"""Local HUD assembly, resource integrity and the recording/playback matrix."""
from itertools import product
import json
from pathlib import Path

import pytest

from app import demo_voice_hud as hud
from app.panorama_resource import rewrite_panorama_block
from app.pov_local import (ALERTS, INJECTION, PROFILE, PROFILES, RADAR, SCRIPT, STYLE,
                           local_template, validate_recipe)
from app.pov_local import TEAM, EQUIPMENT
from app.sound_resource_kv3 import decode
from rebuild_pov_voice_template import recipes
from test_demo_voice_hud import _FakeParser

POV = Path(__file__).resolve().parents[2] / "pov"


@pytest.mark.parametrize("name,profile", PROFILES.items())
def test_clean_build_and_local_composition(name, profile, hud_game):
    recipe = (POV / name).read_bytes()
    assert dict(recipes())[name] == recipe
    entries = validate_recipe(recipe, profile)
    assert RADAR not in entries and ALERTS not in entries and TEAM not in entries and EQUIPMENT not in entries
    assert b"var HudDemoController;" not in recipe
    if profile != b"static":
        assert entries[hud.VOICE_SCRIPT_PATH][28:].startswith(INJECTION)
    path = hud_game / "pak01_dir.vpk"
    original = path.read_bytes()
    session = local_template(recipe, profile, hud_game)
    assert local_template(recipe, profile, hud_game) == session
    assert path.read_bytes() == original
    built = hud.read_inline_vpk(session)
    assert PROFILE not in built
    assert (RADAR in built) == (profile != b"controller")
    assert (hud.VOICE_SCRIPT_PATH in built) == (profile != b"static")
    assert (TEAM in built) == (EQUIPMENT in built) == (RADAR in built)
    if RADAR in built:
        assert b"spec_player" in built[TEAM] and b"CS2InsightPovEnemy" in built[TEAM]
        assert b"visibility:collapse" in built[EQUIPMENT]
        css = built[RADAR]
        for value in (b"overflow:noclip", b"border-radius:50%", b"Radar_VisSize_Square: 250px",
                      b".PI_Above{visibility:collapse", b".PI_Below{visibility:collapse",
                      b"#TI_TowerPackage{width:20px", b"#BombPlantedIcon{visibility:collapse"):
            assert value in css
    nodes = []
    rewrite_panorama_block(built[ALERTS], b"LaCo", lambda b: nodes.extend(
        decode(b)["m_AST"]["m_pRoot"]["vecChildren"]) or b)
    assert nodes[0]["vecChildren"][-1]["child"]["name"] == STYLE
    assert nodes[1]["child"]["child"]["name"] == SCRIPT
    assert nodes[2]["test"] == "preserve"
    for key in entries.keys() - {PROFILE, hud.VOICE_SCRIPT_PATH}:
        assert built[key] == entries[key]


def test_updates_invalidate_cache_and_bad_resources_fail_closed(hud_game):
    recipe = (POV / "pov_voice_template.vpk").read_bytes()
    path = hud_game / "pak01_dir.vpk"
    entries = hud.read_inline_vpk(path.read_bytes())
    initial = local_template(recipe, b"pov", hud_game)
    from app.pov_local import script_envelope
    entries[hud.VOICE_SCRIPT_PATH] = script_envelope(b"var HudDemoController; // GetDemoControllerState updated")
    path.write_bytes(hud.write_inline_vpk(entries))
    current = local_template(recipe, b"pov", hud_game)
    assert current != initial and b"updated\n" + INJECTION in current
    path.write_bytes(path.read_bytes().replace(b"updated", b"corrupt"))
    with pytest.raises(ValueError, match="integrity"):
        local_template(recipe, b"pov", hud_game)
    entries.pop(RADAR)
    path.write_bytes(hud.write_inline_vpk(entries))
    with pytest.raises(ValueError, match="hudradar"):
        local_template(recipe, b"pov", hud_game)
    with pytest.raises(ValueError):
        validate_recipe(current, b"pov")
    with pytest.raises(ValueError):
        validate_recipe(recipe, b"controller")
    path.unlink()
    with pytest.raises(ValueError, match="pak01_dir"):
        local_template(recipe, b"pov", hud_game)


@pytest.mark.parametrize("route", ["obs", "auxiliary", "advanced"])
@pytest.mark.parametrize("voice", ["team", "enemy", "all", "mute"])
def test_local_hud_options(hud_game, route, voice):
    advanced = route == "advanced"
    pov = route == "obs"
    profile = b"pov" if pov else b"controller"
    name = next(k for k, v in PROFILES.items() if v == profile)
    recipe = (POV / name).read_bytes()
    template = local_template(recipe, profile, hud_game)
    for idx, (mode, position, enabled, audio) in enumerate(product(
            ("hybrid", "active", "always"), hud.INPUT_HUD_POSITIONS, (False, True), (False, True))):
        scale = (75, 100, 125)[idx % 3]
        volume = (25, 50, 75, 100)[(idx // 3) % 4]
        combat = bool(idx % 2)
        result = hud.build_demo_voice_hud_vpk("match.dem", template, parser_factory=_FakeParser,
            voice_mode=voice, advanced_playback_enabled=advanced, pov_visuals_enabled=pov or advanced,
            input_hud_enabled=enabled, input_hud_display_mode=mode, input_hud_position=position,
            input_audio_enabled=audio, input_hud_scale_percent=scale, input_audio_volume_percent=volume,
            combat_stats_enabled=combat)
        raw = result.vpk_bytes
        entries = hud.read_inline_vpk(raw)
        assert (RADAR in entries) == pov and PROFILE not in entries
        script = entries[hud.VOICE_SCRIPT_PATH]
        assert script.count(INJECTION) == 1 and b"var HudDemoController;" in script
        packed = json.loads(script.split(hud.VOICE_DATA_BEGIN)[1].split(hud.VOICE_DATA_END)[0])
        assert packed[hud.INPUT_PRESENTATION_PAYLOAD_INDEX] == [
            int(enabled), mode, scale, int(audio), volume, int(combat), position]
        assert packed[hud.VOICE_MODE_PAYLOAD_INDEX] == voice
        assert packed[hud.POV_VISUALS_PAYLOAD_INDEX] == int(pov or advanced)
        assert bool(packed[hud.ADVANCED_PLAYBACK_PAYLOAD_INDEX]) == advanced
