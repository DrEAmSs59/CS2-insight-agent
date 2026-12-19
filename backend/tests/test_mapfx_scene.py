import hashlib
import itertools
import json

import pytest

from app.demo_voice_hud import read_inline_vpk
from app.mapfx_scene import OFF_SHA256, compose_scene, parse_scene, scene_profile, snow_footsteps
from app.night_storm_vpk import LIGHTNING_PARTICLE, RAIN_PARTICLE
from app.skybox_vpk import MAP_SKY_MATERIAL_PATHS
from app.snow_vpk import SNOW_MAPS
from app.weather_effects import WeatherEffectError, normalize_weather_effect_id, weather_effect_console_commands
from mapfx_test_assets import workshop_assets


def test_scene_codec_and_ground_footsteps():
    for light, ground, rain, snow, bolt in itertools.product(
            ("day", "rain", "snow", "night_storm"), ("dry", "wet", "snow"), *([range(3)] * 3)):
        token = f"fx2.{light}.{ground}.{rain}{snow}{bolt}"
        scene = parse_scene(token)
        assert scene.host_flags == (7 if rain else 6)
        assert snow_footsteps(token) == (ground == "snow")
        assert bool(weather_effect_console_commands(token)) == (light == "night_storm")
        assert normalize_weather_effect_id(token.upper()) == ("default" if token == "fx2.day.dry.000" else token)
    for token in ("fx2.day.dry.300", "fx2.day.dry.01", "fx2.day.ice.010", "fx2.../snow.212"):
        with pytest.raises(WeatherEffectError):
            normalize_weather_effect_id(token)
    assert snow_footsteps("blizzard") and not snow_footsteps("thundersnow")


def test_old_pack_requires_update_for_a_new_recipe(tmp_path):
    with pytest.raises(ValueError, match="Update the MapFX"):
        with scene_profile(tmp_path, parse_scene("fx2.day.snow.212"), "de_dust2"):
            pytest.fail("missing catalog must not fall back to another scene")


@pytest.mark.parametrize("name", sorted(SNOW_MAPS))
def test_v2_catalog_and_independent_layers(name):
    weather = workshop_assets() / "weather_effects"
    path = weather / "scene_v2" / f"{name}.json"
    if not path.is_file():
        pytest.skip("requires a MapFX v2 test pack")
    catalog = json.loads(path.read_bytes())
    assert len(catalog["entities"]) == 16
    assert len(catalog["outputs"]) == 24
    for light, ground, bits in itertools.product(("day", "rain", "snow", "night_storm"),
                                                 ("dry", "wet", "snow"), (6, 7)):
        pair = f"{light}-{ground}"
        assert len(catalog["outputs"][f"{pair}-{bits}"]["expected_output_sha256"]) == 64
        entity = catalog["entities"][f"{light}-{bits + 8 * (ground == 'snow')}"]
        assert (weather / entity["payload_relative_path"]).stat().st_size == entity["payload_size"]
        rows = catalog["ground"][pair]
        assert len({r["entry_path"] for r in rows}) == len(rows)
        if ground == "wet":
            assert any("overlay" in r["entry_path"] for r in rows)
        assert any(r["kind"] == "main_world_physics_surfaces" for r in rows) == (ground == "snow")
    for recipe in ("day.dry.002", "night_storm.dry.000", "rain.snow.000", "day.wet.120",
                   "night_storm.snow.211", "snow.wet.021", "day.snow.010"):
        scene = parse_scene("fx2." + recipe)
        package = read_inline_vpk(compose_scene(weather, scene, name, None))
        assert any(k.startswith("materials/rain_rework/") and "/ground_" in k for k in package) == (scene.ground == "wet")
        assert "particles/rain_fx/rain.vpcf_c" not in package
        for sky in MAP_SKY_MATERIAL_PATHS[name]:
            assert (sky in package) == (scene.light != "day")
        assert (RAIN_PARTICLE in package) == bool(scene.rain)
        if scene.bolt:
            assert "materials/nightstorm/bolt.vtex_c" in package
        assert (hashlib.sha256(package[LIGHTNING_PARTICLE]).hexdigest() != OFF_SHA256) == bool(scene.bolt)
        assert ("materials/insight_weather/snowflake.vtex_c" in package) == bool(scene.snow)
        for region in ("core", "edge"):
            flakes = package[f"particles/insight_weather/flakes_{region}.vpcf_c"]
            assert (hashlib.sha256(flakes).hexdigest() != OFF_SHA256) == bool(scene.snow)
        assert "materials/particle/rain_streak.vtex_c" not in package
