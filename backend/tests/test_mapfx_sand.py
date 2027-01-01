import hashlib
import json
import os
from pathlib import Path

import pytest

from app import mapfx_sand as sand
from app.demo_voice_hud import read_inline_vpk, write_inline_vpk
from app.map_postprocess_vpk import MAP_ENVIRONMENT_POSTPROCESS_PATHS
from app.mapfx_scene import (
    OFF_SHA256, RAIN_PARTICLE, SAND_EFFECT, Scene, compose_scene, parse_scene, scene_profile,
    snow_footsteps,
)
from app.skybox_vpk import MAP_SKY_MATERIAL_PATHS
from app.weather_effects import (
    WeatherEffectError, normalize_weather_effect_id, shadow_launch_args, weather_effect_console_commands,
)


def test_sand_single_preset():
    assert normalize_weather_effect_id(" FX2.SAND.DRY.000 ") == SAND_EFFECT
    scene = parse_scene(SAND_EFFECT)
    assert scene == Scene("sand", "dry", 0, 0, 0)
    assert not scene.needs_frost_variant and not snow_footsteps(SAND_EFFECT)
    assert shadow_launch_args(SAND_EFFECT) == weather_effect_console_commands(SAND_EFFECT) == ()
    assert sand.COOL == {"de_nuke", "de_cache"}
    assert sand.WARM == {"de_inferno", "de_mirage", "de_dust2", "de_anubis", "de_ancient"}


@pytest.mark.parametrize("token", [
    "fx2.industrial.dry.000", "fx2.sand.wet.000", "fx2.sand.soaked.000", "fx2.sand.snow.000",
    "fx2.sand.dry.100", "fx2.sand.dry.010", "fx2.sand.dry.001", "fx2.sand.dry.000.dyn",
])
def test_no_second_style_or_mixed_weather(token):
    assert parse_scene(token) is None
    with pytest.raises(WeatherEffectError):
        normalize_weather_effect_id(token)


def test_invalid_or_missing_sand_fails_before_mount(tmp_path):
    scene = parse_scene(SAND_EFFECT)
    with pytest.raises(ValueError, match="unavailable"):
        compose_scene(tmp_path, scene, "de_unknown", None)
    with pytest.raises(ValueError, match="Missing"):
        compose_scene(tmp_path, scene, "de_cache", None)
    with pytest.raises(ValueError, match="dry"):
        compose_scene(tmp_path, Scene("sand", "wet", 0, 0, 0), "de_nuke", None)
    folder = tmp_path / sand.FOLDER
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="Mismatched"):
        with scene_profile(tmp_path, scene, "de_dust2"):
            pytest.fail("invalid manifest accepted")


@pytest.mark.parametrize("name", sorted(sand.COOL | sand.WARM))
def test_same_selection_routes_real_map_assets_and_retains_hud(name):
    if not os.getenv("SAND_PACK"):
        pytest.skip("set SAND_PACK to an extracted MapFX pack")
    root = Path(os.environ["SAND_PACK"]) / "weather_effects"
    recipe = (root / sand.FOLDER / "manifest.json").read_bytes()
    book = json.loads(recipe)
    stamp = hashlib.sha256(recipe).hexdigest()
    teal = name == "de_cache" and stamp in (sand.CACHE_TEAL_RECIPE, sand.CACHE_SOFT_RECIPE)
    cache_tint = [113, 175, 172] if stamp == sand.CACHE_SOFT_RECIPE else [102, 178, 174]
    scene = parse_scene(SAND_EFFECT)
    row = book["maps"][name]
    warm = name in sand.WARM
    latest = "ancient.vtex_c" in book["layers"]
    mist = ("white" if name == "de_ancient" else "industrial" if not warm else None) if latest else None
    active = warm or latest
    assert row.get("mist") == mist
    regional = row.get("regional", False)
    clay = name == "de_inferno" and sand.TERRACOTTA_SKY in book["layers"]
    assert row.get("terracotta", False) == clay
    if regional:
        assert name != "de_dust2"
        assert row.get("amber", False) == (warm and not clay and not mist)
        assert all(row.get(k, False) == active for k in ("flow", "haze", "scatter", "fine"))
    style = "sand" if warm else "industrial"
    assert row["style"] == style and bool(row["origins"]) == active
    key = "panorama/scripts/hud.vjs_c"
    base = write_inline_vpk({key: b"demo-hud"})
    entries = read_inline_vpk(compose_scene(root, scene, name, base))
    assert entries[key] == b"demo-hud"
    assert RAIN_PARTICLE not in entries and (sand.DRIFT in entries) == active
    assert (sand.GRAIN in entries) == row.get("flow", False)
    clouds = latest or "cloud.vtex_c" in book["layers"] and name in {"de_inferno", "de_mirage", "de_dust2"}
    assert row.get("ground_cloud", False) == clouds
    assert (sand.CLOUD in entries) == (sand.CLOUD_TEXTURE in entries) == clouds
    if clouds:
        particle = "inferno_cloud.vpcf_c" if name == "de_inferno" else "cloud.vpcf_c"
        if mist:
            particle = f"{mist}_cloud.vpcf_c"
        cache = name == "de_cache" and "cache_cloud.vpcf_c" in book["layers"]
        if cache:
            particle = "cache_cloud.vpcf_c"
        assert hashlib.sha256(entries[sand.CLOUD]).hexdigest() == book["layers"][particle]
        yard = cache or (name == "de_nuke" and "nuke_ground.vtex_c" in book["layers"])
        mask = "nuke_ground.vtex_c" if yard else "cloud.vtex_c"
        assert hashlib.sha256(entries[sand.CLOUD_TEXTURE]).hexdigest() == book["layers"][mask]
    for foreign in (sand.CLOUD, sand.CLOUD_TEXTURE):
        with pytest.raises(ValueError, match="Conflicting"):
            compose_scene(root, scene, name, write_inline_vpk({foreign: b"foreign"}))
    haze = row.get("haze", False)
    assert all((k in entries) == haze for k in sand.HAZE_TEXTURES)
    if haze:
        assert (name == "de_dust2" or (regional and active)) and row["flow"]
        for path, spec in sand.HAZE_TEXTURES.items():
            assert hashlib.sha256(entries[path]).hexdigest() == book["layers"][spec]
    with pytest.raises(ValueError, match="Conflicting"):
        compose_scene(root, scene, name, write_inline_vpk({next(iter(sand.HAZE_TEXTURES)): b"foreign"}))
    if row.get("flow"):
        assert name == "de_dust2" or (regional and active)
        for particle, spec in (sand.TERRACOTTA_FLOW if clay else sand.FLOW_LAYERS).items():
            if mist:
                prefix = "cache" if teal else mist
                spec = f"{prefix}_flow.vpcf_c" if particle == sand.DRIFT else f"{prefix}_grain.vpcf_c"
            assert hashlib.sha256(entries[particle]).hexdigest() == book["layers"][spec]
    elif warm:
        assert hashlib.sha256(entries[sand.DRIFT]).hexdigest() == book["layers"]["sand_drift.vpcf_c"]
    assert not any(k.startswith(("sounds/", "soundevents/")) for k in entries)
    for disabled in sand.DISABLED:
        assert hashlib.sha256(entries[disabled]).hexdigest() == OFF_SHA256
    for path in MAP_SKY_MATERIAL_PATHS[name]:
        assert hashlib.sha256(entries[path]).hexdigest() == book["layers"][style + ".vmat_c"]
    post = sand.FINE_POST if row.get("fine") else style + ".vpost_c"
    assert row.get("fine", False) == (sand.FINE_POST in book["layers"] and (name == "de_dust2" or (regional and active)))
    sky = style + ".vtex_c"
    if mist:
        assert row["fog"]["env_gradient_fog"]["fogcolor"] == (
            [232, 236, 236] if mist == "white" else cache_tint if teal else [145, 167, 165])
        prefix = "ancient" if mist == "white" else "industrial"
        post, sky = prefix + ".vpost_c", prefix + ".vtex_c"
        if teal:
            assert book["layers"]["cache.vpost_c"] != book["layers"]["industrial.vpost_c"]
            post = "cache.vpost_c"
    if clay:
        assert row["fog"]["env_gradient_fog"]["fogcolor"] == [198, 181, 159]
        post, sky = "inferno.vpost_c", "inferno.vtex_c"
    for path, layer in [(sand.SKY, sky), (MAP_ENVIRONMENT_POSTPROCESS_PATHS[name], post)]:
        assert hashlib.sha256(entries[path]).hexdigest() == book["layers"][layer]
    with scene_profile(root, scene, name) as (folder, manifest):
        assert folder == root
        profile = manifest["maps"][name]
        assert profile["status"] == book["status"]
        assert profile["main_source"]["expected_output_sha256"] == row["main"]
        entity, = profile["loose_outer_replacements"]
        assert entity["kind"] == "main_entity_lump" and entity["payload_sha256"] == row["entity"]
    with pytest.raises(ValueError, match="Conflicting"):
        compose_scene(root, scene, name, write_inline_vpk({RAIN_PARTICLE: b"rain"}))
