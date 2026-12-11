"""Versioned layouts composed into Free OBS recording sessions."""
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class HudPlacement(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    scale: float = Field(ge=.5, le=1.75)


class HudComponent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    visible: bool | None = None
    placement: HudPlacement | None = None


ComponentKey = Annotated[str, Field(min_length=1, max_length=1024, pattern=r"^[a-zA-Z0-9_./:-]+$")]


class AnyHudLayout(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[2] = 2
    coordinateSpace: Literal["travel", "viewport"] = "travel"
    enabled: bool = True
    defaultVisible: bool = True
    crosshairPreset: Literal['white', 'green', 'cyan', 'yellow', 'none'] | None = None
    components: dict[ComponentKey, HudComponent] = Field(default_factory=dict, max_length=4096)

    @model_validator(mode="before")
    @classmethod
    def upgrade_two_component_layout(cls, data):
        if not isinstance(data, dict) or data.get("version", 1) != 1 or "components" in data:
            return data
        if set(data) - {"version", "hideOthers", "radar", "killfeed"}:
            raise ValueError("Unknown AnyHUD v1 layout fields")
        hide = data.get("hideOthers", True)
        if not isinstance(hide, bool) or not {"radar", "killfeed"} <= data.keys():
            raise ValueError("Incomplete AnyHUD v1 layout")
        return {"version": 2, "defaultVisible": not hide, "components": {
            key: {"visible": True, "placement": data[key]} for key in ("radar", "killfeed")
        }}


CROSSHAIR_COLORS = {
    'white': (255, 255, 255), 'green': (0, 255, 0),
    'cyan': (0, 255, 255), 'yellow': (255, 255, 0),
}


def crosshair_commands(layout: AnyHudLayout | None) -> list[str]:
    """Use CS2's own reticle through ordinary game commands."""
    if layout is None or not layout.enabled or layout.crosshairPreset is None:
        return []
    hidden = layout.crosshairPreset == 'none'
    rgb = CROSSHAIR_COLORS['white' if hidden else layout.crosshairPreset]
    return [
        'cl_show_observer_crosshair 0', 'cl_observed_bot_crosshair 0', f'crosshair {0 if hidden else 1}',
        'cl_crosshairstyle 4', f'cl_crosshair_length {0 if hidden else 8}', 'cl_crosshair_thickness 2',
        'cl_crosshair_gap 4', 'cl_crosshair_screen_height 1080',
        'cl_crosshairdot 0', 'cl_crosshair_t 0', 'cl_crosshair_recoil 0',
        'cl_crosshair_drawoutline 1', 'cl_crosshairoutline_r 0',
        'cl_crosshairoutline_g 0', 'cl_crosshairoutline_b 0', 'cl_crosshairoutline_a 255',
        'cl_crosshaircolor_a 255',
        *(f'cl_crosshaircolor_{channel} {value}' for channel, value in zip('rgb', rgb)),
    ]


def bind_anyhud(vpk, config):
    from .demo_voice_hud import read_inline_vpk, write_inline_vpk, VOICE_SCRIPT_PATH
    from .panorama_resource import rewrite_panorama_data
    folder = Path(__file__).parent
    config = {"layout": AnyHudLayout.model_validate(config["layout"]).model_dump()}
    settings = json.dumps(config, ensure_ascii=True, separators=(",",":" )).replace("<", "\\u003c")
    sources = ("anyhud_geometry.js", "anyhud_components.js", "anyhud_panorama.js")
    body = b"\n".join((folder / name).read_bytes() for name in sources)
    addon = ("\n/* INSIGHT_ANYHUD_BEGIN */\n;(function(){const anyConfig="+settings+";\n").encode() + body + b"\n})();\n/* INSIGHT_ANYHUD_END */\n"
    entries = read_inline_vpk(vpk)
    def edit(data):
        begin, finish = b"/* INSIGHT_ANYHUD_BEGIN */", b"/* INSIGHT_ANYHUD_END */"
        if data.count(begin) != data.count(finish) or data.count(begin) > 1:
            raise ValueError("AnyHUD 脚本边界无效")
        if begin in data:
            start, stop = data.index(begin), data.index(finish)
            if stop < start:
                raise ValueError("AnyHUD 脚本边界无效")
            data = data[:start] + data[stop+len(finish):]
        end = data.rfind(b"\n})();")
        if end < 0 or data[end:].strip()!=b"})();":
            raise ValueError("AnyHUD 找不到本次 Panorama 脚本的控制器上下文")
        return data[:end]+addon+data[end:]
    entries[VOICE_SCRIPT_PATH]=rewrite_panorama_data(entries[VOICE_SCRIPT_PATH],edit)
    return write_inline_vpk(entries)
