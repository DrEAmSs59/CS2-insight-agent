"""Map-specific scene and finish settings stored in a recording preset."""

import re

from .demo_map_name import normalize_demo_map_name
from .map_material_vpk import DEFAULT_MAP_MATERIAL_ID, WAXED_REFLECTION_MAP_MATERIAL_ID
from .weather_effects import normalize_weather_effect_id


def normalize_map_overrides(value: object) -> dict[str, dict[str, str]]:
    """Validate snapshots, keeping explicit original/original distinct from inheritance."""
    if not isinstance(value, dict):
        raise ValueError("recording_map_overrides must be an object")
    result = {}
    for raw, settings in value.items():
        name = normalize_demo_map_name(raw) if isinstance(raw, str) else ""
        if isinstance(raw, str) and raw.strip().lower() == "unknown":
            name = "unknown"
        if not re.fullmatch(r"(?:unknown|(?:de|cs|ar)_[a-z0-9][a-z0-9_-]*)", name) or len(name) > 128:
            raise ValueError("invalid recording_map_overrides map name")
        if name in result:
            raise ValueError(f"duplicate recording_map_overrides map: {name}")
        if not isinstance(settings, dict) or settings.keys() != {"recording_weather_effect", "recording_map_material"}:
            raise ValueError(f"invalid recording_map_overrides fields for {name}")
        effect = settings["recording_weather_effect"]
        material = settings["recording_map_material"]
        if not isinstance(effect, str) or not effect.strip() or not isinstance(material, str):
            raise ValueError(f"invalid recording_map_overrides values for {name}")
        material = material.strip().lower()
        if material not in (DEFAULT_MAP_MATERIAL_ID, WAXED_REFLECTION_MAP_MATERIAL_ID, "waxed_reflection_strong"):
            raise ValueError(f"invalid map finish for {name}")
        result[name] = {
            "recording_weather_effect": normalize_weather_effect_id(effect),
            "recording_map_material": material,
        }
    return result
