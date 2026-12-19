"""Real map composition and restore transactions, using a temporary game installation."""
import hashlib
import json
import zlib

import pytest

from app.demo_voice_hud import read_inline_vpk, write_inline_vpk
from app.map_postprocess_vpk import MAP_ENVIRONMENT_POSTPROCESS_PATHS
from app.night_storm_vpk import (
    LIGHTNING_PARTICLE, NIGHT_STORM_MAPS, RAIN_PARTICLE,
    NightStormVpkError, compose_night_storm_vpk,
)
from app.pov_hud_manager import PovHudError
from app.skybox_vpk import MAP_SKY_MATERIAL_PATHS
from app.weather_effects import visual_layer_console_commands, weather_effect_console_commands
from test_chroma_main_map import _make_inline_vpk, _reference_patch_inline_vpk
from test_pov_chroma_runtime import _manager_fixture


def digest(data):
    return hashlib.sha256(data).hexdigest()


def add_map(pov_dir, csgo, name):
    assets = pov_dir / "weather_effects/night_storm"
    (assets / name).mkdir(parents=True, exist_ok=True)
    entity = f"maps/{name}/entities/default_ents.vents_c"
    source = _make_inline_vpk({entity: (b"", b"original-entities"), f"maps/{name}/original.nav": (b"", b"nav")})
    game_map = csgo / "maps" / f"{name}.vpk"
    game_map.parent.mkdir(exist_ok=True)
    game_map.write_bytes(source)
    payload = f"{name}-storm-hosts-lights-and-night-exposure".encode()
    relative = f"{name}/entities.bin"
    (assets / relative).write_bytes(payload)
    expected = _reference_patch_inline_vpk(game_map, {entity: payload})
    row = dict(kind="main_entity_lump", status="validated", entry_path=entity,
               source_package_relative_path=f"maps/{name}.vpk", source_package_size=len(source),
               source_package_sha256=digest(source), original_size=len(b"original-entities"),
               original_sha256=digest(b"original-entities"), original_crc32=f'{zlib.crc32(b"original-entities"):08x}',
               payload_relative_path=relative, payload_size=len(payload), payload_sha256=digest(payload),
               payload_crc32=f"{zlib.crc32(payload):08x}")
    path = assets / "manifest.json"
    manifest = json.loads(path.read_text()) if path.exists() else {"schema_version": 2, "effect_id": "night_storm", "maps": {}}
    manifest["maps"][name] = dict(status="validated", main_source=dict(
        source_package_relative_path=f"maps/{name}.vpk", source_package_size=len(source), source_package_sha256=digest(source),
        output_logical_path=f"maps/{name}.vpk", expected_output_size=len(expected), expected_output_sha256=digest(expected),
        expected_output_entry_count=2), loose_outer_replacements=[row])
    path.write_text(json.dumps(manifest))
    entries = {LIGHTNING_PARTICLE: b"storm-bolts", RAIN_PARTICLE: b"rain-not-snow",
               MAP_ENVIRONMENT_POSTPROCESS_PATHS[name]: b"per-map-night-exposure",
               "materials/storm/fixture.vmat_c": b"single-emission-layer"}
    entries.update({target: b"night-sky" for target in MAP_SKY_MATERIAL_PATHS[name]})
    path = assets / "visuals.json"
    visuals = json.loads(path.read_text()) if path.exists() else {"schema_version": 1, "maps": {}}
    rows = []
    for index, (target, data) in enumerate(entries.items()):
        relative = f"{name}/{index}.bin"
        (assets / relative).write_bytes(data)
        rows.append(dict(target=target, payload=relative, size=len(data), sha256=digest(data)))
    visuals["maps"][name] = rows
    path.write_text(json.dumps(visuals))
    return assets, game_map, source, expected, entries


@pytest.mark.parametrize("name", sorted(NIGHT_STORM_MAPS))
def test_all_seven_maps_install_exact_night_storm_and_restore(monkeypatch, tmp_path, name):
    manager, pov, csgo, gameinfo = _manager_fixture(monkeypatch, tmp_path)
    _, game_map, original, expected, entries = add_map(pov, csgo, name)
    original_gi = gameinfo.read_bytes()
    manager.install(map_name=name, weather_effect_id="night_storm")
    assert game_map.read_bytes() == expected
    assert read_inline_vpk((csgo / "pov.vpk").read_bytes()) == entries
    assert manager._read_manifest()["weather_effect_id"] == "night_storm"
    assert manager._read_manifest()["weather_main_map"]["official_visual_resources_only"] is False
    assert manager.restore()["verified"]
    assert game_map.read_bytes() == original and gameinfo.read_bytes() == original_gi
    assert not (csgo / "pov.vpk").exists() and not manager.status()["needs_restore"]


def test_changing_maps_restores_previous_map(monkeypatch, tmp_path):
    manager, pov, csgo, _ = _manager_fixture(monkeypatch, tmp_path)
    _, first, original_first, _, _ = add_map(pov, csgo, "de_cache")
    _, second, original_second, expected, entries = add_map(pov, csgo, "de_nuke")
    manager.install(map_name="de_cache", weather_effect_id="night_storm")
    manager.install(map_name="de_nuke", weather_effect_id="night_storm")
    assert first.read_bytes() == original_first and second.read_bytes() == expected
    assert read_inline_vpk((csgo / "pov.vpk").read_bytes()) == entries
    assert manager.restore()["verified"] and second.read_bytes() == original_second


@pytest.mark.parametrize("payload", ["0.bin", "entities.bin"])
def test_corrupt_payload_fails_without_touching_game(monkeypatch, tmp_path, payload):
    manager, pov, csgo, gameinfo = _manager_fixture(monkeypatch, tmp_path)
    assets, game_map, original, _, _ = add_map(pov, csgo, "de_mirage")
    original_gi = gameinfo.read_bytes()
    (assets / "de_mirage" / payload).write_bytes(b"corrupt")
    with pytest.raises(PovHudError):
        manager.install(map_name="de_mirage", weather_effect_id="night_storm")
    assert game_map.read_bytes() == original and gameinfo.read_bytes() == original_gi
    assert not (csgo / "pov.vpk").exists() and not manager.status()["needs_restore"]


def test_composer_preserves_demo_hud_and_rejects_conflicts(monkeypatch, tmp_path):
    _, pov, csgo, _ = _manager_fixture(monkeypatch, tmp_path)
    assets, _, _, _, entries = add_map(pov, csgo, "de_ancient")
    hud = {"panorama/scripts/custom_game/pov.js": b"demo-specific-hud"}
    result = compose_night_storm_vpk(assets_dir=assets, map_name="de_ancient", base_vpk_bytes=write_inline_vpk(hud))
    assert read_inline_vpk(result) == {**hud, **entries}
    with pytest.raises(NightStormVpkError, match="conflicts"):
        compose_night_storm_vpk(assets_dir=assets, map_name="de_ancient",
                               base_vpk_bytes=write_inline_vpk({RAIN_PARTICLE: b"snow-flakes"}))


@pytest.mark.parametrize("failure", ["missing-lightning", "duplicate", "preview-cfg", "escape"])
def test_invalid_visual_sets_rejected(monkeypatch, tmp_path, failure):
    _, pov, csgo, _ = _manager_fixture(monkeypatch, tmp_path)
    assets, _, _, _, _ = add_map(pov, csgo, "de_dust2")
    path = assets / "visuals.json"
    manifest = json.loads(path.read_text())
    rows = manifest["maps"]["de_dust2"]
    if failure == "missing-lightning":
        rows.pop(0)
    elif failure == "duplicate":
        rows.append(rows[0])
    elif failure == "preview-cfg":
        rows[0]["target"] = "cfg/preview.cfg"
    else:
        rows[0]["payload"] = "../outside.bin"
    path.write_text(json.dumps(manifest))
    with pytest.raises(NightStormVpkError):
        compose_night_storm_vpk(assets_dir=assets, map_name="de_dust2")


def test_unsupported_map_and_separate_weather_commands(tmp_path):
    with pytest.raises(ValueError):
        compose_night_storm_vpk(assets_dir=tmp_path, map_name="de_train")
    commands = visual_layer_console_commands(map_material_id="default", weather_effect_id="night_storm")
    assert commands == ("sv_cheats 1", "mat_fullbright 0", "r_directlighting 1", "r_indirectlighting 1", "r_rendersun 0")
    assert weather_effect_console_commands("rain") == weather_effect_console_commands("default") == ()
