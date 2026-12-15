"""Compose the downloaded payloads without launching CS2 or reading installation assets."""

import pytest

from app.demo_voice_hud import read_inline_vpk
from app.map_material_vpk import compose_recording_map_material_vpk
from app.night_storm_vpk import compose_night_storm_vpk
from app.snow_vpk import SNOW_MAPS, compose_snow_vpk
from app.weather_effects import WEATHER_BASE, WEATHER_EFFECT_IDS
from app.weather_particle_vpk import compose_rain_particle_override_vpk, compose_weather_layers
from mapfx_test_assets import workshop_assets


@pytest.mark.parametrize("map_name", sorted(SNOW_MAPS))
def test_workshop_weather_survives_every_ground_finish(map_name):
    root = workshop_assets()
    weather = root / "weather_effects"

    def finish(material, base=None):
        return compose_recording_map_material_vpk(
            assets_dir=root / "map_materials", material_id=material,
            map_name=map_name, base_vpk_bytes=base,
        )

    bases = {
        "rain": compose_rain_particle_override_vpk(
            assets_dir=weather / "rain_particles", map_name=map_name,
            base_vpk_bytes=finish("rain_puddles"),
        ).vpk_bytes,
        "snow": compose_snow_vpk(assets_dir=weather / "snow", map_name=map_name),
        "night_storm": compose_night_storm_vpk(assets_dir=weather / "night_storm", map_name=map_name),
    }
    for effect in sorted(WEATHER_EFFECT_IDS - {"default"}):
        payload = bases[WEATHER_BASE.get(effect, effect)]
        if effect in WEATHER_BASE:
            payload = compose_weather_layers(weather / "layers", effect, payload, map_name).vpk_bytes
        particles = {k: v for k, v in read_inline_vpk(payload).items() if k.endswith(".vpcf_c")}
        assert particles, effect
        for material in ("default", "waxed_reflection", "waxed_reflection_strong"):
            entries = read_inline_vpk(finish(material, payload))
            assert all(entries[name] == binary for name, binary in particles.items()), (effect, material)
