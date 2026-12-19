"""Build narrow weather particle overrides without changing map environments.

This route deliberately reuses an existing map-created particle entity.  For
the Train probe, the map still creates its native ``rain_volume`` systems; the
temporary outer ``pov.vpk`` only resolves that logical particle path to CS2's
installed ``snow`` particle definition.
"""

from __future__ import annotations

import hashlib
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import chroma_skybox_child as _vpk
from .demo_voice_hud import read_inline_vpk, write_inline_vpk
from .skybox_vpk import normalize_skybox_map_name


TRAIN_SNOW_PROBE_MAP = "de_train"
TRAIN_RAIN_PARTICLE_PATH = "particles/rain_fx/rain_volume.vpcf_c"
TRAIN_RAIN_PARTICLE_PATHS = (
    "particles/rain_fx/rain_edge_ground.vpcf_c",
    "particles/rain_fx/rain_edge_sparse_ground.vpcf_c",
    "particles/rain_fx/rain_edge_sparse_longdrop.vpcf_c",
    "particles/rain_fx/rain_edge_sparse.vpcf_c",
    "particles/rain_fx/rain_edge.vpcf_c",
    "particles/rain_fx/rain_lamp_circle_drip.vpcf_c",
    "particles/rain_fx/rain_medium_area_ground.vpcf_c",
    "particles/rain_fx/rain_single_drip_ground.vpcf_c",
    "particles/rain_fx/rain_single_drip.vpcf_c",
    "particles/rain_fx/rain_small_area_ground.vpcf_c",
    "particles/rain_fx/rain_small_edge.vpcf_c",
    TRAIN_RAIN_PARTICLE_PATH,
)
OFFICIAL_SNOW_PARTICLE_PATH = "particles/rain_fx/snow.vpcf_c"

# All seven maps use the refined small rain hosts. Only this accepted particle
# may enter the normal rain package; map environment resources stay separate.
RAIN_PARTICLE_MAP_PATHS = {
    name: "particles/rain_fx/rain_single_128.vpcf_c"
    for name in (
        "de_dust2", "de_mirage", "de_cache", "de_inferno",
        "de_anubis", "de_ancient", "de_nuke",
    )
}
_RAIN_PARTICLE_IDENTITIES = {
    "rain_single_128.vpcf_c": (
        2359, "8886c3d877b41a27b14dcce350f1839dd14d2a7802783c24a2be99e466382191",
    ),
}


class WeatherParticleVpkError(RuntimeError):
    """An installed particle could not be verified or safely aliased."""


@dataclass(frozen=True)
class WeatherParticleVpkBuild:
    vpk_bytes: bytes
    metadata: dict[str, Any]


def compose_rain_particle_override_vpk(
    *,
    assets_dir: Path,
    map_name: object,
    base_vpk_bytes: bytes | None = None,
) -> WeatherParticleVpkBuild:
    """Override only the rain resource already referenced by this map's hosts."""
    normalized_map = normalize_skybox_map_name(map_name)
    target = RAIN_PARTICLE_MAP_PATHS.get(normalized_map)
    if target is None:
        raise WeatherParticleVpkError(
            f"accepted rain particles do not support map: {normalized_map}"
        )
    filename = Path(target).name
    source = Path(assets_dir) / filename
    if not source.is_file() or source.is_symlink():
        raise WeatherParticleVpkError(f"rain particle resource is unavailable: {source}")
    payload = source.read_bytes()
    identity = (len(payload), hashlib.sha256(payload).hexdigest())
    if identity != _RAIN_PARTICLE_IDENTITIES[filename]:
        raise WeatherParticleVpkError(f"rain particle failed integrity validation: {source}")
    entries = read_inline_vpk(base_vpk_bytes) if base_vpk_bytes is not None else {}
    existing = entries.get(target)
    if existing is not None and existing != payload:
        raise WeatherParticleVpkError(f"temporary VPK already overrides rain: {target}")
    entries[target] = payload
    output = write_inline_vpk(entries)
    return WeatherParticleVpkBuild(
        vpk_bytes=output,
        metadata={
            "schema_version": 1,
            "route": "accepted_rain_particle_override",
            "map_name": normalized_map,
            "appearance_profile": "mirage-rain-master-v1",
            "target_particle": target,
            "source_size": identity[0],
            "source_sha256": identity[1],
            "output_size": len(output),
            "output_sha256": hashlib.sha256(output).hexdigest(),
            "native_particle_entity_reused": True,
            "new_particle_entity_created": False,
            "official_visual_resources_only": False,
        },
    )


def _archive_path(directory_vpk: Path, archive_index: int) -> Path:
    name = directory_vpk.name
    suffix = "_dir.vpk"
    if not name.lower().endswith(suffix):
        raise WeatherParticleVpkError(
            f"official particle package is not a directory VPK: {directory_vpk}"
        )
    stem = name[: -len(suffix)]
    return directory_vpk.with_name(f"{stem}_{archive_index:03d}.vpk")


def _read_verified_entry(directory_vpk: Path, entry_path: str) -> bytes:
    try:
        header, _tree, entries = _vpk._open_package(directory_vpk)
    except (OSError, ValueError, TypeError, _vpk.ChromaSkyboxChildError) as exc:
        raise WeatherParticleVpkError(
            f"could not read official particle package: {directory_vpk}"
        ) from exc

    entry = entries.get(entry_path)
    if entry is None:
        raise WeatherParticleVpkError(
            f"installed CS2 package is missing particle resource: {entry_path}"
        )

    if entry.archive_index == _vpk._INLINE_ARCHIVE_INDEX:
        body_path = directory_vpk
        body_offset = header.data_start + entry.offset
    else:
        body_path = _archive_path(directory_vpk, entry.archive_index)
        body_offset = entry.offset

    try:
        with body_path.open("rb") as stream:
            stream.seek(body_offset)
            body = stream.read(entry.length)
    except OSError as exc:
        raise WeatherParticleVpkError(
            f"could not read official particle archive: {body_path}"
        ) from exc
    if len(body) != entry.length:
        raise WeatherParticleVpkError(
            f"official particle archive entry is truncated: {entry_path}"
        )

    payload = entry.preload + body
    if (zlib.crc32(payload) & 0xFFFFFFFF) != entry.crc32:
        raise WeatherParticleVpkError(
            f"official particle archive entry failed CRC validation: {entry_path}"
        )
    return payload


def build_train_snow_particle_override_vpk(
    *,
    csgo_dir: Path,
    map_name: object,
    base_vpk_bytes: bytes | None = None,
) -> WeatherParticleVpkBuild:
    """Alias Train's native rain-volume resource to CS2's official snow effect."""

    normalized_map = normalize_skybox_map_name(map_name)
    if normalized_map != TRAIN_SNOW_PROBE_MAP:
        raise WeatherParticleVpkError(
            "native precipitation snow probe only supports de_train"
        )

    directory_vpk = Path(csgo_dir) / "pak01_dir.vpk"
    if not directory_vpk.is_file() or directory_vpk.is_symlink():
        raise WeatherParticleVpkError(
            f"official CS2 particle package is unavailable: {directory_vpk}"
        )

    snow_payload = _read_verified_entry(directory_vpk, OFFICIAL_SNOW_PARTICLE_PATH)
    entries = read_inline_vpk(base_vpk_bytes) if base_vpk_bytes is not None else {}
    for target_path in TRAIN_RAIN_PARTICLE_PATHS:
        existing = entries.get(target_path)
        if existing is not None and existing != snow_payload:
            raise WeatherParticleVpkError(
                f"temporary VPK already overrides Train precipitation: {target_path}"
            )
        entries[target_path] = snow_payload
    output = write_inline_vpk(entries)

    return WeatherParticleVpkBuild(
        vpk_bytes=output,
        metadata={
            "schema_version": 1,
            "route": "native_precipitation_particle_alias",
            "map_name": normalized_map,
            "source_package": "pak01_dir.vpk",
            "source_particle": OFFICIAL_SNOW_PARTICLE_PATH,
            "source_size": len(snow_payload),
            "source_sha256": hashlib.sha256(snow_payload).hexdigest(),
            "target_particle": TRAIN_RAIN_PARTICLE_PATH,
            "target_particles": list(TRAIN_RAIN_PARTICLE_PATHS),
            "target_particle_count": len(TRAIN_RAIN_PARTICLE_PATHS),
            "output_size": len(output),
            "output_sha256": hashlib.sha256(output).hexdigest(),
            "native_particle_entity_reused": True,
            "new_particle_entity_created": False,
            "in_game_validation": "pending",
        },
    )

# Local output of Valve's resource compiler. Mixed particles refer to the snow
# child at its authored logical path; the map retains its original emitter origins.
_LAYER_HASHES = {
    "snowflake": "4c5d376c9be803202f0a74938de687efb77676bbea34a0ef5c27e7ec33e5c4a9",
    "blizzard": "08d62a5701a25f27be7aae238b512cdf109fe93bc5970e9b36129055a7e041e8",
    "blizzard_edge": "dd081e7be52a9d87be45aaa44330e09c73ce428f9c2f8cd81b6aa5edf9ddf3ad",
    "downpour": "48af83894b1296f6ea7b1f548c844c443e275df7dc4fc82a8c1569a110348fd4",
    "lightning": "9705a201f5cbe04718e933f0470cf5afd851589cd8522fc012215711b59af21b",
    "sleet": "5bf129b26fb8579093fdb155536e9507c4d903a3f1d36315687baa477ff508f6",
    "snow": "c0143ffd77c92d23bb687c95f706bae07b472211c22d9b7410c2955520773376",
    "thundersnow": "796ce3a2b491e369f25c075401adaef290acfce7621f79b95d8bba118f84212f",
}
_FLAKE = "materials/insight_weather/snowflake.vtex_c"
_SMALL = "particles/rain_fx/rain_single_128.vpcf_c"
_EDGE = "particles/rain_fx/rain_single_800.vpcf_c"
_BOLT = "particles/mirage_storm/lightning.vpcf_c"
_LAYER_TARGETS = {
    "downpour": {_SMALL: "downpour"},
    "sleet": {_SMALL: "sleet", "particles/insight_weather/snow.vpcf_c": "snow"},
    "blizzard": {_SMALL: "blizzard", _EDGE: "blizzard_edge"},
    "thunderstorm": {_SMALL: "downpour", _BOLT: "lightning"},
    "thundersnow": {_SMALL: "thundersnow", _BOLT: "lightning",
                    "particles/insight_weather/blizzard.vpcf_c": "blizzard"},
}


def compose_weather_layers(assets: Path, preset: str, package: bytes, map_name: str) -> WeatherParticleVpkBuild:
    entries = read_inline_vpk(package)
    targets = _LAYER_TARGETS[preset]
    if preset == "blizzard" and map_name == TRAIN_SNOW_PROBE_MAP:
        targets = {path: "blizzard_edge" if "edge" in path or "drip" in path else "blizzard"
                   for path in TRAIN_RAIN_PARTICLE_PATHS}
    if preset in {"sleet", "blizzard", "thundersnow"}:
        targets = {**targets, _FLAKE: "snowflake"}
    for target, name in targets.items():
        if target != _FLAKE and not target.startswith("particles/insight_weather/") and target not in entries:
            raise WeatherParticleVpkError(f"Weather profile has no emitter resource for {target}")
        data = (assets / (name + Path(target).suffix)).read_bytes()
        if hashlib.sha256(data).hexdigest() != _LAYER_HASHES[name]:
            raise WeatherParticleVpkError(f"Invalid compiled weather layer: {name}")
        entries[target] = data
    return WeatherParticleVpkBuild(
        vpk_bytes=write_inline_vpk(entries),
        metadata={"schema_version": 1, "route": "layered_weather_particles", "effect_id": preset,
                  "map_name": map_name, "particles": {target: _LAYER_HASHES[name] for target, name in targets.items()}},
    )
