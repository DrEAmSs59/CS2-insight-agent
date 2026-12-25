"""Independent MapFX weather, lighting and terrain for Workshop scene catalogs."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile

from .demo_voice_hud import read_inline_vpk, write_inline_vpk
from .map_material_vpk import compose_recording_map_material_vpk
from .night_storm_vpk import compose_night_storm_vpk, LIGHTNING_PARTICLE, RAIN_PARTICLE
from .skybox_vpk import MAP_SKY_MATERIAL_PATHS
from .snow_assets import safe_path, snow_payload_root
from .snow_vpk import SNOW_MAPS, compose_snow_vpk, _compose_snow_vpk
from .weather_particle_vpk import _LAYER_HASHES, compose_rain_particle_override_vpk

BOLT_TEXTURE = "materials/nightstorm/bolt.vtex_c"
OFF_SHA256 = "a38ad442c5d0fea583791e638ffb5b3b7aadd7b9ddf25a5783d55e83969a51a4"
SCENE_PATTERN = re.compile(r"fx2\.(day|rain|snow|night_storm)\.(dry|wet|snow)\.([012])([012])([012])")


@dataclass(frozen=True)
class Scene:
    light: str
    ground: str
    rain: int
    snow: int
    bolt: int

    @property
    def needs_frost_variant(self) -> bool:
        # Rain takes precedence over player frost, even under winter lighting.
        winter = self.light == "snow"
        frost = not self.rain and (winter or self.snow > 0 or self.ground == "snow")
        return frost != winter

    @property
    def host_flags(self) -> int:
        # Both flake groups and the lightning host stay in the verified map.
        # Rain additionally switches engine rain traces, requiring a second map.
        return 7 if self.rain else 6


def parse_scene(value: object) -> Scene | None:
    match = SCENE_PATTERN.fullmatch(str(value))
    if not match:
        return None
    light, ground, *levels = match.groups()
    return Scene(light, ground, *map(int, levels))


def snow_footsteps(value: object) -> bool:
    scene = parse_scene(value)
    return scene.ground == "snow" if scene else value in ("snow", "blizzard")


def _layer(root, name):
    suffix = ".vtex_c" if name == "snowflake" else ".vpcf_c"
    data = (root / "layers" / (name + suffix)).read_bytes()
    if hashlib.sha256(data).hexdigest() != _LAYER_HASHES[name]:
        raise ValueError(f"MapFX layer integrity failure: {name}")
    return data


def compose_scene(root: Path, scene: Scene, name: str, base: bytes | None,
                  *, winter_root: Path | None = None) -> bytes:
    """Assign independent resource names so snow cannot replace rain textures."""
    if name not in SNOW_MAPS:
        raise ValueError(f"MapFX scene unavailable on {name}")
    off_path = root / "scene_v2" / "off.vpcf_c"
    if not off_path.is_file() or off_path.is_symlink():
        raise ValueError("请先更新 MapFX 工坊资源包 / Update the MapFX Workshop pack for layered scenes")
    off = off_path.read_bytes()
    if hashlib.sha256(off).hexdigest() != OFF_SHA256:
        raise ValueError("MapFX disabled particle integrity failure")
    entries = read_inline_vpk(base) if base else {}
    night = {}
    if scene.light == "night_storm" or scene.bolt or scene.ground == "wet":
        night = read_inline_vpk(compose_night_storm_vpk(assets_dir=root / "night_storm", map_name=name))
    if scene.light == "night_storm":
        entries.update({k: v for k, v in night.items()
                        if not k.endswith(".vpcf_c") and "/ground_" not in k and k != BOLT_TEXTURE})
    if scene.ground == "wet":
        folder = "outdoor_wet_v5" if name == "de_mirage" else name + "_mirage_storm_v1"
        targets = {k: v for k, v in night.items() if k.startswith(f"materials/rain_rework/{folder}/ground_")}
        if not targets:
            raise ValueError(f"Missing wet ground materials for {name}")
        entries.update(targets)
    if scene.bolt:
        entries[BOLT_TEXTURE] = night[BOLT_TEXTURE]
    if scene.light == "snow" or scene.ground == "snow":
        winter = read_inline_vpk(
            _compose_snow_vpk(assets_dir=winter_root, map_name=name, base_vpk_bytes=None)
            if winter_root else compose_snow_vpk(assets_dir=root / "snow", map_name=name)
        )
        for key, data in winter.items():
            if key.endswith(".vpcf_c") or key == "materials/particle/rain_streak.vtex_c":
                continue
            environment = (key in MAP_SKY_MATERIAL_PATHS[name]
                           or key.startswith(("materials/skybox/", "materials/effects/", "lighting/")))
            if (scene.light == "snow" if environment else scene.ground == "snow"):
                entries[key] = data
    wet_ground = scene.ground == "wet" and scene.light != "night_storm"
    if wet_ground or scene.light == "rain":
        wet = compose_recording_map_material_vpk(assets_dir=root.parent / "map_materials",
                                                 material_id="rain_puddles", map_name=name)
        for key, data in read_inline_vpk(wet).items():
            if key.endswith(".vpcf_c"):
                continue
            if (scene.light == "rain" if key in MAP_SKY_MATERIAL_PATHS[name] else wet_ground):
                entries[key] = data
    if scene.light in ("rain", "snow"):
        # Some older Inferno donors supply only the primary sky material.
        # The secondary sky used by certain demos must follow it as well.
        primary, *aliases = MAP_SKY_MATERIAL_PATHS[name]
        for alias in aliases:
            entries.setdefault(alias, entries[primary])
    if scene.rain:
        if scene.rain == 2:
            entries[RAIN_PARTICLE] = _layer(root, "downpour")
        else:
            rain = compose_rain_particle_override_vpk(assets_dir=root / "rain_particles", map_name=name)
            entries.update(read_inline_vpk(rain.vpk_bytes))
    if scene.snow:
        entries["materials/insight_weather/snowflake.vtex_c"] = _layer(root, "snowflake")
    for kind in ("core", "edge"):
        particle = "snow" if scene.snow == 1 else ("blizzard_edge" if kind == "edge" else "blizzard")
        entries[f"particles/insight_weather/flakes_{kind}.vpcf_c"] = _layer(root, particle) if scene.snow else off
    entries[LIGHTNING_PARTICLE] = (night[LIGHTNING_PARTICLE] if scene.bolt == 1
                                   else _layer(root, "lightning") if scene.bolt else off)
    return write_inline_vpk(entries)


def _scene_variant(catalog: dict, scene: Scene) -> dict:
    if not scene.needs_frost_variant or "frost_variants" not in catalog:
        return catalog
    variants = catalog["frost_variants"]
    if not isinstance(variants, dict) or variants.get("schema_version") != 1:
        raise ValueError("请更新结霜资源 / Update the MapFX frost resources")
    # Entity and final VPK identity must always come from the same catalog.
    return variants


@contextmanager
def scene_profile(root: Path, scene: Scene, name: str, *, winter_root: Path | None = None):
    if name not in SNOW_MAPS:
        raise ValueError(f"MapFX scene unavailable on {name}")
    file = root / "scene_v2" / f"{name}.json"
    if not file.is_file():
        raise ValueError("请先更新 MapFX 工坊资源包 / Update the MapFX Workshop pack for layered scenes")
    catalog = json.loads(file.read_bytes())
    pair = f"{scene.light}-{scene.ground}"
    mask = scene.host_flags | (8 if scene.ground == "snow" else 0)
    variant = _scene_variant(catalog, scene)
    entity = variant["entities"][f"{scene.light}-{mask}"]
    rows = [entity, *catalog["ground"][pair]]
    output = dict(variant["outputs"][f"{pair}-{scene.host_flags}"])
    profile = {
        "status": output.pop("status", "candidate_requires_in_game_gate"),
        "main_source": {**catalog["source"], **output},
        "loose_outer_replacements": rows,
    }
    manifest = {"schema_version": 2, "maps": {name: profile}}
    if scene.ground != "snow":
        yield root, manifest
        return
    # The snow archive is per-map and temporary. Stage just its companions
    # alongside it, without ever writing into the installed Workshop directory.
    winter = nullcontext(winter_root) if winter_root else snow_payload_root(root / "snow", name)
    with winter as snow, tempfile.TemporaryDirectory(prefix="mapfx-scene-") as tmp:
        folder = Path(tmp)
        for row in rows:
            rel = safe_path(row["payload_relative_path"] + (".delta" if "physics_delta" in row else ""))
            category, tail = rel.split("/", 1)
            if category not in ("snow", "scene_v2", "night_storm"):
                raise ValueError("Unexpected scene payload")
            origin = snow if category == "snow" else root / category
            path = origin / tail
            if not path.resolve().is_relative_to(origin.resolve()) or path.is_symlink():
                raise ValueError("Unsafe scene payload")
            dst = folder / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dst)
        yield folder, manifest
