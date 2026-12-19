"""Verified outer resources for the seven-map VPK snow effect."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath

from .demo_voice_hud import read_inline_vpk, write_inline_vpk
from .skybox_vpk import normalize_skybox_map_name
from .map_postprocess_vpk import MAP_ENVIRONMENT_POSTPROCESS_PATHS
from .snow_assets import snow_payload_root

SNOW_MAPS = frozenset({"de_dust2", "de_mirage", "de_cache", "de_inferno", "de_anubis", "de_ancient", "de_nuke"})


class SnowVpkError(ValueError):
    """Snow resources are missing, incompatible, or have changed."""


def compose_snow_vpk(*, assets_dir: Path, map_name: object, base_vpk_bytes: bytes | None = None) -> bytes:
    name = normalize_skybox_map_name(map_name)
    if name not in SNOW_MAPS:
        raise SnowVpkError(f"snow is not supported for map: {name}")
    with snow_payload_root(assets_dir, name) as root:
        return _compose_snow_vpk(assets_dir=root, map_name=name, base_vpk_bytes=base_vpk_bytes)


def _compose_snow_vpk(*, assets_dir: Path, map_name: str, base_vpk_bytes: bytes | None) -> bytes:
    name = map_name
    root = Path(assets_dir).resolve()
    manifest = json.loads((root / "visuals.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
        raise SnowVpkError("unsupported snow visual manifest")
    profiles = manifest.get("maps")
    resources = profiles.get(name) if isinstance(profiles, dict) else None
    if not isinstance(resources, list) or not resources:
        raise SnowVpkError(f"missing snow visual resources: {name}")
    entries = read_inline_vpk(base_vpk_bytes) if base_vpk_bytes is not None else {}
    seen: set[str] = set()
    for item in resources:
        if not isinstance(item, dict):
            raise SnowVpkError("invalid snow resource entry")
        target = str(item.get("target", ""))
        relative = str(item.get("payload", ""))
        for path in (target, relative):
            parts = PurePosixPath(path)
            if not path or "\\" in path or ":" in path or parts.is_absolute() or ".." in parts.parts or str(parts) != path:
                raise SnowVpkError(f"unsafe snow resource path: {path}")
        is_visual = target.startswith(("particles/", "materials/")) and target.endswith((".vpcf_c", ".vmat_c", ".vtex_c"))
        is_environment = target == MAP_ENVIRONMENT_POSTPROCESS_PATHS[name]
        if not (is_visual or is_environment):
            raise SnowVpkError(f"unsupported snow resource target: {target}")
        if target in seen:
            raise SnowVpkError(f"duplicate snow resource: {target}")
        seen.add(target)
        source = root / relative
        if source.is_symlink() or not source.resolve().is_relative_to(root):
            raise SnowVpkError(f"snow resource escapes assets directory: {relative}")
        data = source.read_bytes()
        if len(data) != item.get("size") or hashlib.sha256(data).hexdigest() != item.get("sha256"):
            raise SnowVpkError(f"snow resource integrity mismatch: {relative}")
        if target in entries and entries[target] != data:
            raise SnowVpkError(f"snow resource conflicts with existing VPK: {target}")
        entries[target] = data
    if MAP_ENVIRONMENT_POSTPROCESS_PATHS[name] not in seen:
        raise SnowVpkError(f"missing snow environment postprocess: {name}")
    return write_inline_vpk(entries)
