import hashlib
import itertools
import json
import os
from pathlib import Path
import zlib

import pytest

from app.mapfx_scene import compose_scene, parse_scene, scene_profile, snow_footsteps
from app.mapfx_soaked import check_wall_finishes, restore_model
from app.weather_effects import normalize_weather_effect_id


def test_soaked_roundtrip_keeps_all_weather_controls_independent():
    for light in ("rain", "day", "snow", "night_storm"):
        for levels in itertools.product("012", repeat=3):
            key = f"fx2.{light}.soaked.{''.join(levels)}"
            scene = parse_scene(key)
            wet = parse_scene(key.replace(".soaked.", ".wet."))
            assert normalize_weather_effect_id(key) == key and not snow_footsteps(key)
            assert scene.settings() == {**wet.settings(), "ground": "soaked"}
            assert scene.needs_frost_variant == wet.needs_frost_variant
            assert scene.host_flags == wet.host_flags


def test_unapproved_overlays_rejected():
    fake = {"maps/de_mirage/worldnodes/n0_lr0_c49_s_mesh_overlay49.vmdl_c":
            {"source": "1"*64, "result": "2"*64}}
    for name in ("de_mirage", "de_dust2"):
        with pytest.raises(ValueError, match="Unexpected wall overlay"):
            check_wall_finishes(name, fake)
    check_wall_finishes("de_mirage", {"plain.vmdl_c": {}})


def test_corrupt_wet_patches_rejected():
    def stamp(b):
        return hashlib.sha256(b).hexdigest()
    original = b"model"
    expected = b"wet model"
    payload = bytes(a ^ b for a, b in zip(expected, original.ljust(len(expected), b"\0")))
    patch = zlib.compress(payload)
    item = dict(size=len(payload), result=stamp(expected), source=stamp(original), patch=stamp(patch))
    assert restore_model(original, patch, item) == expected
    for bad in (patch[:-1], patch+b"extra", b"wrong", zlib.compress(payload*1024)):
        with pytest.raises(ValueError):
            restore_model(original, bad, dict(item, patch=stamp(bad)))
    with pytest.raises(ValueError):
        restore_model(b"other", patch, item)
    with pytest.raises(ValueError):
        restore_model(original, patch, dict(item, result=stamp(original)))


@pytest.fixture
def resources():
    if not os.getenv("MAPFX_SOAKED"):
        pytest.skip("Set MAPFX_SOAKED to an extracted MapFX pack")
    return Path(os.environ["MAPFX_SOAKED"])/"weather_effects"


def test_soaked_ancient_is_byte_identical(resources):
    for tail in ("day.soaked.000", "night_storm.soaked.211", "rain.soaked.100"):
        scene = parse_scene("fx2."+tail)
        old = parse_scene("fx2."+tail.replace("soaked", "wet"))
        assert compose_scene(resources, scene, "de_ancient", None) == compose_scene(
            resources, old, "de_ancient", None)
        with scene_profile(resources, scene, "de_ancient") as a, scene_profile(resources, old, "de_ancient") as b:
            assert a == b
    assert not (resources/"scene_v2/soaked/de_ancient.json").exists()


@pytest.mark.parametrize("name", ["de_anubis", "de_cache", "de_inferno", "de_mirage", "de_nuke", "de_dust2"])
def test_every_soaked_profile_has_a_matching_baseline(resources, name):
    from app.mapfx_scene import _base_profile

    # Validate the parent before the additional wet-step collision deltas change its digest.
    data = json.loads((resources/f"scene_v2/soaked/{name}.json").read_bytes())
    check_wall_finishes(name, data["models"])
    assert set(data["visual"]) == {"0", "1", "2"}
    used = set()
    for light in ("day", "rain", "snow", "night_storm"):
        for v in itertools.product("012", repeat=3):
            scene = parse_scene(f"fx2.{light}.wet.{''.join(v)}")
            with _base_profile(resources, scene, name, winter_root=None, retail=None, inspect_only=True) as (_, manifest):
                base = manifest["maps"][name]
                used.add(base["main_source"]["expected_output_sha256"])
                by_key = {r["entry_path"]: r for r in base["loose_outer_replacements"]}
                assert not (by_key.keys() - set(data["omit"])) & data["models"].keys()
                assert set(data["omit"]) <= by_key.keys()
                node = by_key[f"maps/{name}/worldnodes/n0.vwnod_c"]
                mode = "night" if light == "night_storm" else "day"
                assert data["nodes"][mode][0] == node["payload_sha256"]
    assert used and used <= data["outputs"].keys()


def test_old_catalog_never_claims_full_scene_resources(resources, tmp_path):
    path = tmp_path/"scene_v2/de_dust2.json"
    path.parent.mkdir()
    path.write_bytes((resources/"scene_v2/de_dust2.json").read_bytes())
    with pytest.raises(ValueError, match="Update the MapFX"):
        with scene_profile(tmp_path, parse_scene("fx2.rain.soaked.100"), "de_dust2"):
            pytest.fail("Missing soaked resources should not default to wet")


@pytest.mark.parametrize("name", ["de_ancient", "de_anubis", "de_cache", "de_dust2", "de_inferno", "de_mirage", "de_nuke"])
@pytest.mark.parametrize("ground", ["wet", "soaked"])
def test_wet_footsteps_follow_the_ground_after_rain_stops(resources, name, ground):
    from app.demo_voice_hud import read_inline_vpk
    from app.mapfx_scene import check_scene_status

    steps = resources / "scene_v2" / "wet_steps" / f"{name}.json"
    if not steps.exists() and not steps.parent.exists():
        pytest.skip("This older pack has no contact sounds")
    audio = json.loads(steps.read_bytes())["audio"]
    assert "soundevents/game_sounds_footsteps.vsndevts_c" in audio
    assert "surfaceproperties/surfaceproperties.vsurf_c" in audio
    for mode, rain in (("day", "000"), ("rain", "100")):
        scene = parse_scene(f"fx2.{mode}.{ground}.{rain}")
        check_scene_status(resources, scene, name)
        sounds = read_inline_vpk(compose_scene(resources, scene, name, None))
        assert all(hashlib.sha256(sounds[key]).hexdigest() == digest for key, digest in audio.items())
