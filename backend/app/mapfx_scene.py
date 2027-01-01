"""Independent MapFX weather, lighting and terrain for Workshop scene catalogs."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, replace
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
SCENE_PATTERN = re.compile(r"fx2\.(day|rain|snow|night_storm)\.(dry|wet|soaked|snow)\.([012])([012])([012])(\.dyn)?")
SAND_EFFECT = "fx2.sand.dry.000"


@dataclass(frozen=True)
class Scene:
    light: str
    ground: str
    rain: int
    snow: int
    bolt: int
    dynamic_shadows: bool = False

    def settings(self) -> dict:
        # Keep pre-switch scene receipts byte-compatible when disabled.
        result = vars(self).copy()
        if not self.dynamic_shadows:
            del result["dynamic_shadows"]
        return result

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
    if str(value) == SAND_EFFECT:
        return Scene("sand", "dry", 0, 0, 0)
    match = SCENE_PATTERN.fullmatch(str(value))
    if not match:
        return None
    light, ground, *levels, dynamic = match.groups()
    if dynamic and light != "night_storm":
        return None
    return Scene(light, ground, *map(int, levels), dynamic_shadows=bool(dynamic))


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
    from .mapfx_wet_steps import add_audio
    data = _compose_base(root, scene, name, base, winter_root=winter_root)
    return add_audio(root, scene, name, data)


def _compose_base(root, scene, name, base, *, winter_root):
    """Assign independent resource names so snow cannot replace rain textures."""
    if name not in SNOW_MAPS:
        raise ValueError(f"MapFX scene unavailable on {name}")
    if scene.light == "sand":
        from .mapfx_sand import compose_sand
        if scene != parse_scene(SAND_EFFECT):
            raise ValueError("Sand requires a dry scene with precipitation and shadows off")
        return compose_sand(root, name, base)
    if scene.ground == "soaked":
        from .mapfx_soaked import apply_visuals
        wet = _compose_base(root, replace(scene, ground="wet"), name, base, winter_root=winter_root)
        return wet if name == "de_ancient" else apply_visuals(root, name, scene.rain, wet)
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


def _dynamic_profile(file: Path, catalog_bytes: bytes, scene: Scene, entity: dict, output_key: str):
    # Only a lamp lump and its expected VPK identity may differ. Never let
    # this optional catalog replace ground, retail inputs or arbitrary paths.
    directory = file.parent / "dynamic"
    path = directory / file.name
    if (scene.light != "night_storm" or not path.is_file() or path.is_symlink()
            or not path.resolve().is_relative_to(file.parent.resolve())):
        raise ValueError("请更新 MapFX 动态投影资源 / Update the MapFX dynamic shadow resources")
    lights = json.loads(path.read_bytes())
    if (not isinstance(lights, dict) or lights.get("schema_version") != 1
            or lights.get("base_sha256") != hashlib.sha256(catalog_bytes).hexdigest()
            or entity["kind"] != "main_entity_lump" or entity["status"] != "validated"):
        raise ValueError("MapFX shadow catalog does not match this scene")
    filename = Path(safe_path(entity["payload_relative_path"])).name
    data = lights["entities"][filename]
    output = lights["outputs"][output_key + ("-frost" if scene.needs_frost_variant else "")]
    status = lights["status"]
    return (
        dict(entity, status=status, payload_relative_path=f"scene_v2/dynamic/{filename}",
             payload_sha256=data["payload_sha256"], payload_size=data["payload_size"],
             payload_crc32=data["payload_crc32"]),
        dict(status=status, expected_output_sha256=output["expected_output_sha256"],
             expected_output_size=output["expected_output_size"]),
    )


class SceneNotConfirmed(ValueError):
    """A well-formed scene whose selected layers are not cleared for this session."""


def require_confirmed_scene(name: str, manifest: dict) -> None:
    """Recording and preflight both reject any unconfirmed scene layer."""
    profile = manifest["maps"][name]
    statuses = {profile["status"], *(row["status"] for row in profile["loose_outer_replacements"])}
    if statuses != {"validated"}:
        raise SceneNotConfirmed("当前地图的场景资源未经验证，请更新 MapFX 资源包。")


@contextmanager
def scene_profile(root: Path, scene: Scene, name: str, *, winter_root: Path | None = None,
                  retail: Path | None = None):
    with _resolved_profile(root, scene, name, winter_root=winter_root, retail=retail,
                           inspect_only=False) as result:
        yield result


def check_scene_status(root: Path, scene: Scene, name: str) -> None:
    """Read the same layer chain without creating a VPK or staging surface files."""
    with _resolved_profile(root, scene, name, winter_root=None, retail=None,
                           inspect_only=True) as (_, manifest):
        require_confirmed_scene(name, manifest)


@contextmanager
def _resolved_profile(root, scene, name, *, winter_root, retail, inspect_only):
    from .mapfx_night_fixtures import add_night_fixtures
    from .mapfx_wall_shadows import add_fixture_shadows
    from .mapfx_wet_steps import add_contacts
    with _base_profile(root, scene, name, winter_root=winter_root, retail=retail, inspect_only=inspect_only) as (path, manifest):
        manifest = add_contacts(root, scene, name, path, manifest)
        manifest = add_fixture_shadows(root, scene, name, path, manifest)
        yield path, add_night_fixtures(root, scene, name, path, manifest)


@contextmanager
def _base_profile(root, scene, name, *, winter_root, retail, inspect_only):
    if scene.light == "sand":
        from .mapfx_sand import sand_profile
        if scene != parse_scene(SAND_EFFECT):
            raise ValueError("Invalid sand scene")
        yield root, sand_profile(root, name)
        return
    if scene.ground == "soaked":
        from .mapfx_soaked import surface_profile
        with _base_profile(root, replace(scene, ground="wet"), name, winter_root=winter_root, retail=retail, inspect_only=inspect_only) as (path, wet):
            if name == "de_ancient":
                yield path, wet
            else:
                with surface_profile(path, name, scene.light, wet, retail, inspect_only=inspect_only) as result:
                    yield result
        return
    if name not in SNOW_MAPS:
        raise ValueError(f"MapFX scene unavailable on {name}")
    file = root / "scene_v2" / f"{name}.json"
    if not file.is_file():
        raise ValueError("请先更新 MapFX 工坊资源包 / Update the MapFX Workshop pack for layered scenes")
    raw = file.read_bytes()
    catalog = json.loads(raw)
    pair = f"{scene.light}-{scene.ground}"
    mask = scene.host_flags | (8 if scene.ground == "snow" else 0)
    variant = _scene_variant(catalog, scene)
    entity = variant["entities"][f"{scene.light}-{mask}"]
    output_key = f"{pair}-{scene.host_flags}"
    output = dict(variant["outputs"][output_key])
    if scene.dynamic_shadows:
        if output.get("status") != "validated":
            raise ValueError("MapFX dynamic shadows require a verified base scene")
        entity, output = _dynamic_profile(file, raw, scene, entity, output_key)
    rows = [entity, *catalog["ground"][pair]]
    profile = {
        "status": output.pop("status", "candidate_requires_in_game_gate"),
        "main_source": {**catalog["source"], **output},
        "loose_outer_replacements": rows,
    }
    manifest = {"schema_version": 2, "maps": {name: profile}}
    if inspect_only or scene.ground != "snow":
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
