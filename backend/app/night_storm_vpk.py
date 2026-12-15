"""Verified, map-specific night-storm visuals, independent of ordinary rain."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath

from .demo_voice_hud import read_inline_vpk, write_inline_vpk
from .map_postprocess_vpk import MAP_ENVIRONMENT_POSTPROCESS_PATHS
from .skybox_vpk import MAP_SKY_MATERIAL_PATHS, normalize_skybox_map_name

NIGHT_STORM_MAPS = frozenset({
    "de_dust2", "de_mirage", "de_cache", "de_inferno",
    "de_anubis", "de_ancient", "de_nuke",
})
LIGHTNING_PARTICLE = "particles/mirage_storm/lightning.vpcf_c"
RAIN_PARTICLE = "particles/rain_fx/rain_single_128.vpcf_c"


class NightStormVpkError(ValueError):
    """Night-storm assets are unavailable, corrupt or incompatible."""


def safe_resource_path(value: object) -> str:
    if (not isinstance(value, str) or not value or any(c in value for c in "\\:\0")
            or PurePosixPath(value).is_absolute()
            or str(PurePosixPath(value)) != value
            or any(p in {".", ".."} for p in value.split("/"))):
        raise NightStormVpkError(f"unsafe night-storm resource path: {value!r}")
    return value


def compose_night_storm_vpk(*, assets_dir: Path, map_name: object,
                            base_vpk_bytes: bytes | None = None) -> bytes:
    name = normalize_skybox_map_name(map_name)
    if name not in NIGHT_STORM_MAPS:
        raise NightStormVpkError(f"night storm is not supported for map: {name}")
    root = Path(assets_dir).resolve()
    manifest = json.loads((root / "visuals.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
        raise NightStormVpkError("unsupported night-storm visual manifest")
    profiles = manifest.get("maps")
    rows = profiles.get(name) if isinstance(profiles, dict) else None
    if not isinstance(rows, list) or not rows:
        raise NightStormVpkError(f"missing night-storm visual resources: {name}")
    entries = read_inline_vpk(base_vpk_bytes) if base_vpk_bytes is not None else {}
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise NightStormVpkError("invalid night-storm resource entry")
        target = safe_resource_path(row.get("target"))
        relative = safe_resource_path(row.get("payload"))
        allowed = ((target.startswith("materials/") and target.endswith((".vmat_c", ".vtex_c")))
                   or (target.startswith("models/") and target.endswith((".vmdl_c", ".vmat_c", ".vtex_c")))
                   or (target.startswith("particles/") and target.endswith(".vpcf_c"))
                   or target in MAP_ENVIRONMENT_POSTPROCESS_PATHS.values())
        if not allowed or target in seen:
            raise NightStormVpkError(f"unsupported or duplicate night-storm resource: {target}")
        source = root / relative
        if source.is_symlink() or not source.resolve().is_relative_to(root):
            raise NightStormVpkError(f"night-storm resource escapes assets directory: {relative}")
        data = source.read_bytes()
        if len(data) != row.get("size") or hashlib.sha256(data).hexdigest() != row.get("sha256"):
            raise NightStormVpkError(f"night-storm resource integrity mismatch: {relative}")
        if target in entries and entries[target] != data:
            raise NightStormVpkError(f"night-storm resource conflicts with existing VPK: {target}")
        entries[target] = data
        seen.add(target)
    required = {LIGHTNING_PARTICLE, RAIN_PARTICLE,
                MAP_ENVIRONMENT_POSTPROCESS_PATHS[name], *MAP_SKY_MATERIAL_PATHS[name]}
    if not required <= seen:
        raise NightStormVpkError(f"missing night-storm weather layers: {sorted(required - seen)}")
    return write_inline_vpk(entries)
