"""Read-only MapFX queue checks and immutable per-map scene selection."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Annotated

from fastapi import HTTPException
from pydantic import BeforeValidator

from ..demo_map_name import normalize_demo_map_name
from ..demo_paths import resolve_demo_path
from ..map_material_vpk import MapMaterialVpkError, normalize_map_material_id
from ..mapfx_scene import SceneNotConfirmed, check_scene_status, parse_scene
from ..recording_map_overrides import normalize_map_overrides
from ..snow_vpk import SNOW_MAPS
from ..weather_effects import normalize_weather_effect_id

MapOverrides = Annotated[dict[str, dict[str, str]], BeforeValidator(normalize_map_overrides)]


class SceneConflict(ValueError):
    pass


REASONS = {
    "unknown_map": "无法从 Demo 确认地图，请检查文件或本次使用原版。",
    "unsupported_weather": "这张地图不支持所选场景与天气。",
    "unsupported_material": "这张地图不支持所选地面反光。",
    "missing_pack": "请先下载 MapFX 工坊资源包。",
    "unconfirmed_scene": "此地图的场景组合尚未通过验证，请更新资源包或改用已验证的场景。",
    "invalid_pack": "请修复 MapFX 工坊资源包。",
    "layers": "请更新 MapFX 分层场景资源。",
    "shadows": "请更新 MapFX 动态投影资源。",
    "soaked": "请更新 MapFX 全景湿润资源。",
    "sand": "请更新 MapFX 扬沙资源。",
}


@dataclass(frozen=True)
class SceneSelection:
    weather: str = "default"
    material: str = "default"

    @property
    def enabled(self):
        return self.weather != "default" or self.material != "default"

    @classmethod
    def from_request(cls, req, cfg=None):
        weather = normalize_weather_effect_id((req.weather or {}).get(
            "id", getattr(cfg, "recording_weather_effect", "default")))
        try:
            material = normalize_map_material_id((req.map_material or {}).get(
                "id", getattr(cfg, "recording_map_material", "default")))
        except MapMaterialVpkError as exc:
            raise ValueError(str(exc)) from exc
        if material == "rain_puddles":
            if weather not in ("default", "rain"):
                raise ValueError("雨天不能与另一种天气效果同时启用。")
            return cls("rain")
        return cls(weather, material)

    def for_map(self, name, overrides):
        values = overrides.get(normalize_demo_map_name(name) or "unknown")
        if values is None:
            return self
        return SceneSelection(values["recording_weather_effect"], values["recording_map_material"])


def _local_pack(cs2_path):
    from .. import mapfx_assets, mapfx_workshop
    from ..mapfx_download import scene_capabilities
    try:
        active = mapfx_assets.installed()
        status, copy = ("ready", None) if active else mapfx_workshop.inspect_workshop(cs2_path)
        if status != "ready":
            return {"error": "missing_pack" if status in ("missing", "invalid_path") else "invalid_pack"}
        return {**scene_capabilities(active, copy), "root": active[0] if active else None,
                "subscription": copy}
    except (mapfx_workshop.MapFxError, ValueError, OSError, KeyError, TypeError):
        return {"error": "invalid_pack"}


def _detect(path):
    from ..pov_hud_manager import PovHudError, _detect_chroma_demo_map_name
    try:
        return _detect_chroma_demo_map_name(path)
    except (PovHudError, OSError, ValueError):
        return "unknown"


class MapFxBatch:
    """One queue snapshot, with no cached decisions shared between submissions."""

    def __init__(self, cs2_path, base, overrides):
        self.cs2_path = cs2_path
        self.base = base
        self.overrides = overrides
        self._maps = {}
        self._reasons = {}
        self._pack = None

    @property
    def pack(self):
        if self._pack is None:
            self._pack = _local_pack(self.cs2_path)
        return self._pack

    @property
    def enabled(self):
        return self.base.enabled or bool(self.overrides)

    def _reason(self, name, scene):
        if name == "unknown" and self.enabled and (
                scene.enabled or "unknown" not in self.overrides):
            return "unknown_map"
        if not scene.enabled:
            return None
        # Preserve the pre-existing standalone Train snow particle probe only.
        if name == "de_train" and scene == SceneSelection("snow"):
            return None
        if scene.weather != "default" and name not in SNOW_MAPS:
            return "unsupported_weather"
        if scene.material != "default" and name not in SNOW_MAPS and name != "de_overpass":
            return "unsupported_material"
        if "error" in self.pack:
            return self.pack["error"]
        layers = parse_scene(scene.weather)
        if layers:
            if not self.pack["scene_layers"]:
                return "layers"
            if layers.dynamic_shadows and not self.pack["dynamic_shadows_supported"]:
                return "shadows"
            if layers.ground == "soaked" and not self.pack["soaked_supported"]:
                return "soaked"
            if layers.light == "sand" and not self.pack["sand_supported"]:
                return "sand"
        root = self.pack["root"]
        if layers:
            from .. import mapfx_assets
            try:
                # A Steam-only installation has no extracted root until first use.
                if self.pack.get("subscription"):
                    root = mapfx_assets.resource_root(self.cs2_path)
                if root:
                    check_scene_status(root / "weather_effects", layers, name)
            except SceneNotConfirmed:
                return "unconfirmed_scene"
            except (mapfx_assets.MapFxError, OSError, ValueError, KeyError, TypeError, AttributeError):
                return "invalid_pack"
        if root and scene.material != "default":
            materials = [scene.material]
            if scene.material == "waxed_reflection_strong":
                materials.append("waxed_reflection")
            for material in materials:
                try:
                    manifest = root / "map_materials" / material / "manifest.json"
                    if not json.loads(manifest.read_bytes())["maps"].get(name):
                        return "unsupported_material"
                except (ValueError, OSError, KeyError, TypeError, AttributeError):
                    return "invalid_pack"
        return None

    def inspect(self, name):
        name = normalize_demo_map_name(name) or "unknown"
        scene = self.base.for_map(name, self.overrides)
        if name not in self._reasons:
            self._reasons[name] = self._reason(name, scene)
        code = self._reasons[name]
        return {"map_name": name, "overridden": name in self.overrides,
                "recording_weather_effect": scene.weather, "recording_map_material": scene.material,
                "reason_code": code, "reason": REASONS.get(code)}

    def require(self, name):
        result = self.inspect(name)
        if result["reason"]:
            raise SceneConflict(f"{result['map_name']} · {result['reason']}")

    def detect(self, path):
        if path is None:
            return "unknown"
        if path not in self._maps:
            self._maps[path] = _detect(path)
        return self._maps[path]

    def resolve(self, path, declared=None):
        name = self.detect(path)
        self.require(name)
        expected = normalize_demo_map_name(declared)
        if expected and name != "unknown" and expected != name:
            raise SceneConflict(f"录制任务地图与 Demo 文件检测结果不一致：{expected} != {name}。")
        return name, self.base.for_map(name, self.overrides)


async def preview_items(requests, batch, demo_db):
    """Prefer existing library caches, without materializing or repairing a Demo."""
    paths = {}
    items = []
    for dto in requests:
        raw = (dto.demo.demo_path or dto.demo.demo_filename).strip()
        if raw not in paths:
            row = await demo_db.get_demo_by_path(raw)
            if row is None:
                row = await demo_db.get_demo_by_cached_path(raw)
            try:
                cached = (row or {}).get("cached_path")
                paths[raw] = (Path(cached).resolve() if cached and Path(cached).is_file()
                              else resolve_demo_path((row or {}).get("path") or raw))
            except (HTTPException, OSError, ValueError):
                paths[raw] = None
        name = await asyncio.to_thread(batch.detect, paths[raw])
        items.append({"request_id": dto.request_id, **await asyncio.to_thread(batch.inspect, name)})
    return items
