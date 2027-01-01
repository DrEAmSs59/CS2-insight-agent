"""Built-in weather modes that reuse resources from the installed CS2 game."""

from __future__ import annotations

from collections.abc import Iterable

from .mapfx_scene import parse_scene
from .mapfx_shadow_policy import SETTING as SHADOW_SETTING
from .map_material_vpk import map_material_console_commands


DEFAULT_WEATHER_EFFECT_ID = "default"
SNOW_WEATHER_EFFECT_ID = "snow"
RAIN_WEATHER_EFFECT_ID = "rain"
NIGHT_STORM_WEATHER_EFFECT_ID = "night_storm"
# Only one official map is staged. Mixed presets attach both precipitation
# systems to that map's outdoor hosts through the outer particle package.
WEATHER_BASE = {"downpour": "rain", "sleet": "rain", "blizzard": "snow", "thunderstorm": "night_storm",
                "thundersnow": "night_storm"}
WEATHER_EFFECT_IDS = frozenset(
    {DEFAULT_WEATHER_EFFECT_ID, SNOW_WEATHER_EFFECT_ID, RAIN_WEATHER_EFFECT_ID,
     NIGHT_STORM_WEATHER_EFFECT_ID, *WEATHER_BASE}
)


class WeatherEffectError(ValueError):
    """A requested weather mode is unknown or unavailable."""


def normalize_weather_effect_id(value: object) -> str:
    effect_id = str(value or DEFAULT_WEATHER_EFFECT_ID).strip().lower()
    if effect_id == "fx2.day.dry.000":
        return DEFAULT_WEATHER_EFFECT_ID
    if effect_id not in WEATHER_EFFECT_IDS and not parse_scene(effect_id):
        raise WeatherEffectError(f"unsupported weather effect: {effect_id}")
    return effect_id


def shadow_launch_args(value: object) -> tuple[str, ...]:
    scene = parse_scene(str(value).strip().lower())
    return (f"+{SHADOW_SETTING}", "1") if scene and scene.dynamic_shadows else ()


def weather_effect_console_commands(value: object) -> tuple[str, ...]:
    selected = normalize_weather_effect_id(value)
    scene = parse_scene(selected)
    if (scene.light if scene else WEATHER_BASE.get(selected, selected)) == NIGHT_STORM_WEATHER_EFFECT_ID:
        # Same render settings as the seven manual previews, without development
        # logging, teleport aliases, or a dependency on their exec files.
        commands = ("sv_cheats 1", "mat_fullbright 0", "r_directlighting 1",
                    "r_indirectlighting 1", "r_rendersun 0")
        if scene and scene.dynamic_shadows:
            return (*commands, f"{SHADOW_SETTING} 1")
        return commands
    return ()


def merge_console_command_groups(*groups: Iterable[str]) -> tuple[str, ...]:
    merged: list[str] = []
    saw_cheats = False
    for group in groups:
        for command in group:
            if command == "sv_cheats 1":
                if saw_cheats:
                    continue
                saw_cheats = True
            merged.append(str(command))
    return tuple(merged)


def visual_layer_console_commands(
    *,
    map_material_id: object,
    weather_effect_id: object,
) -> tuple[str, ...]:
    return merge_console_command_groups(
        map_material_console_commands(map_material_id),
        weather_effect_console_commands(weather_effect_id),
    )
