"""Materialize an Insight HUD template exclusively from the configured CS2 install."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re
import struct

from . import chroma_skybox_child as vpk
from .demo_voice_hud import VOICE_DATA_BEGIN, VOICE_DATA_END, VOICE_SCRIPT_PATH, read_inline_vpk, write_inline_vpk
from .panorama_resource import rewrite_panorama_block, rewrite_panorama_data
from .sound_resource_kv3 import decode, encode

TEAM = "panorama/styles/hud/hudteamcounter.vcss_c"
EQUIPMENT = "panorama/styles/hud/hudteamcounter-equipmentinfo.vcss_c"
PROFILE = "insight/local_hud_v1.txt"
ALERTS = "panorama/layout/hud/hudalerts.vxml_c"
RADAR = "panorama/styles/hud/hudradar.vcss_c"
STYLE = "panorama/styles/hud/hudalerts_insight.vcss_c"
SCRIPT = "panorama/scripts/hud/hudalerts_insight.vjs_c"
INJECTION = b"/*__CS2_INSIGHT_INJECTION_BEGIN__*/"
PROFILES = {"pov_default.vpk": b"static", "pov_voice_template.vpk": b"pov",
            "pov_advanced_playback_template.vpk": b"controller"}


def script_envelope(source: bytes) -> bytes:
    # Build tools edit the same DATA slot as session binding. No Valve header,
    # debug information or controller code is copied into this temporary envelope.
    return struct.pack("<IHHII4sII", 28 + len(source), 12, 0, 8, 1, b"DATA", 8, len(source)) + source


def validate_recipe(raw: bytes, profile: bytes) -> dict[str, bytes]:
    entries = read_inline_vpk(raw)
    if profile not in PROFILES.values() or entries.get(PROFILE) != profile:
        raise ValueError("POV 模板版本或类型不匹配，请更新软件或录制扩展")
    allowed = {PROFILE, STYLE, SCRIPT, "soundevents/soundevents_addon.vsndevts_c"}
    if profile != b"static":
        allowed.add(VOICE_SCRIPT_PATH)
        resource = entries.get(VOICE_SCRIPT_PATH, b"")
        source = resource[28:]
        if (resource != script_envelope(source) or not source.startswith(INJECTION)
                or any(source.count(marker) != 1 for marker in (INJECTION, VOICE_DATA_BEGIN, VOICE_DATA_END))):
            raise ValueError("POV 模板包含无效控制器")
    if not allowed.issubset(entries) or any(
        not re.fullmatch(r"sounds/cs2_insight/input/[a-z0-9-]+\.vsnd_c", name)
        for name in entries.keys() - allowed
    ):
        raise ValueError("POV 模板资源缺失或包含非自研条目")
    return entries


def _include(name):
    return {"eType": "INCLUDE", "child": {"eType": "REFERENCE_COMPILED", "name": name},
            "sourceLineColumn": [0, 0]}


def _alerts(block: bytes) -> bytes:
    layout = decode(block)
    nodes = layout["m_AST"]["m_pRoot"]["vecChildren"]
    if ([n["eType"] for n in nodes] != ["STYLES", "PANEL"]
            or nodes[1]["name"] != "CSGOHudAlerts"):
        raise ValueError("CS2 提示面板结构已变化")
    styles = nodes[0]["vecChildren"]
    if not any(s["child"]["name"].removesuffix("_c") == "panorama/styles/hud/hudalerts.vcss" for s in styles):
        raise ValueError("CS2 提示样式已变化")
    styles.append(_include(STYLE))
    nodes.insert(1, {"eType": "SCRIPTS", "child": _include(SCRIPT), "sourceLineColumn": [0, 0]})
    return encode(layout, block[4:20])


def _radar(data: bytes) -> bytes:
    if data[4:6] != b"\0\0":
        raise ValueError("CS2 雷达样式格式已变化")
    css = data[6:].decode("utf-8")

    def change(pattern, replacement):
        nonlocal css
        css, count = re.subn(pattern, replacement, css)
        if count != 1:
            raise ValueError(f"CS2 雷达规则已变化 {pattern}")

    def rule(selector, edit):
        # Match whole selectors so e.g. #Radar never edits #Radar__Square.
        change(r"(^|[;}])(\s*" + re.escape(selector) + r"\s*\{)([^{}]*)\}",
               lambda m: m[1] + m[2] + edit(m[3]) + "}")

    for key, size in (("VisSize", 250), ("Overlay", 248)):
        change(r"(@define\s+Radar_" + key + r"_Square:\s*)\d+px;", rf"\g<1>{size}px;")
    hide = "visibility:collapse;opacity:0;width:0px;height:0px;"
    rule(".PI_Text", lambda _: "visibility:collapse;opacity:0;}"
         ".HUD--team--ct .PI_Color_T,.HUD--team--terrorist .PI_Color_CT{" + hide)
    rule("#Radar", lambda old: re.sub(r"\bclip:[^;]+;", "", old) + "overflow:noclip;")
    for suffix in ("", "--Inner", "--InnerTransform", "--Border"):
        def circle(old):
            if suffix == "--Border":
                old = re.sub(r"(?:border-color|visibility):[^;]+;", "", old)
                old += "border-color:white;visibility:visible;"
            return old + "border-radius:50% / 50%;"
        rule("#Radar__Square" + suffix, circle)
    # Keep new game rules (e.g. Tower) independent from hidden POV bomb icons.
    css = css.replace("#RI_BombDefuserPackage,", "#RI_BombDefuserPackage{" + hide + "}")
    for selector in (".PI_Above", ".PI_Below", "#DirectionalIndicator", "#RI_BombDefuserPackage",
                     "#BombPlantedIcon", "#BombPlantedIconMedium", "#BombPlantedIconFast"):
        rule(selector, lambda _: hide)
    rule("#CreateBombPack", lambda _: hide + "img-shadow:none;")
    rule(".BombZone_OnMap", lambda _: "opacity:0;height:0%;")
    return data[:6] + css.encode("utf-8")


def _team_style(data, equipment=False):
    # Preserve the installed resource-reference table before the first CSS rule.
    start = data.index(b"@define ")
    css = data[start:].decode("utf8")

    def rule(selector, replacement):
        nonlocal css
        pattern = r"(^|[;}])(\s*" + re.escape(selector) + r"\s*\{)([^{}]*)\}"
        css, count = re.subn(pattern, lambda m: m[1] + m[2] + replacement(m[3]) + "}", css)
        if count != 1:
            raise ValueError(f"CS2 队伍样式已变化 {selector}")

    if equipment:
        rule(".SHOW-EQUIPINFO .equipinfo-root", lambda _: "opacity:0;visibility:collapse;")
        rule(".SHOW-EQUIPINFO .equipinfo__bg-container,#ScoreAndTimeAndBomb .equipinfo__bg-container",
             lambda _: "visibility:collapse;")
        rule(".Avatar__SpectateTarget .equipinfo__bg-container .equipinfo__bg",
             lambda _: "border:2.5px solid white;")
    else:
        # Free's original avatar pulse, hidden enemy health/kit and name layout.
        rule(".Avatar__SpectateTarget #AvatarImage", lambda _:
             "animation-name:spec_player;animation-duration:0.5s;animation-timing-function:linear;"
             "animation-iteration-count:1;")
        for selector in (".Avatar__SpectateTarget .AvatarL_BG", ".SHOW-EQUIPINFO .AvatarL_BG",
                         ".SHOW-EQUIPINFO .healthbar-container"):
            rule(selector, lambda _: "")
        rule(".dead #AvatarL__ImageBG", lambda _: "opacity:0.1;")
        for selector in (".AvatarL__name", ".healthbar-container .healthbar__health-number Label"):
            rule(selector, lambda old: old + "visibility:collapse;")
        rule("#PlayerCount", lambda old: old + "opacity:1;")
        css = css.rstrip("\0") + (
            "@keyframes 'spec_player'{0%{brightness:1;}10%{brightness:5;}100%{brightness:1;}}"
            ".Avatar__SpectateTarget .equipinfo__bg{brightness:4;}"
            ".CS2InsightPovEnemy .healthbar-container,.CS2InsightPovEnemy .AvatarL__DefuseKit{opacity:0;}"
            ".dead .AvatarL__name{opacity:0.5;}"
        ) + ("\0" if data.endswith(b"\0") else "")
    return data[:start] + css.encode("utf8")


@lru_cache(maxsize=3)
def _index(path, identity):
    with path.open("rb") as stream:
        header = vpk._read_header(stream, file_size=identity[0])
        entries = vpk._parse_tree(stream.read(header.tree_size))
    return header, {key: entries[key] for key in (ALERTS, RADAR, VOICE_SCRIPT_PATH, TEAM, EQUIPMENT) if key in entries}


@lru_cache(maxsize=6)
def _assemble(recipe, profile, layout, radar, controller, team, equipment):
    entries = validate_recipe(recipe, profile)
    del entries[PROFILE]
    entries[ALERTS] = rewrite_panorama_block(layout, b"LaCo", _alerts)
    if radar is not None:
        entries[RADAR] = rewrite_panorama_data(radar, _radar)
        entries[TEAM] = rewrite_panorama_data(team, _team_style)
        entries[EQUIPMENT] = rewrite_panorama_data(equipment, lambda b: _team_style(b, True))
    if controller is not None:
        injection = entries[VOICE_SCRIPT_PATH][28:]

        def append(stock):
            if (stock.count(b"var HudDemoController;") != 1 or INJECTION in stock
                    or VOICE_DATA_BEGIN in stock or b"GetDemoControllerState" not in stock):
                raise ValueError("CS2 Demo 控制器不兼容")
            return stock.rstrip(b"\0\r\n ") + b"\n" + injection

        entries[VOICE_SCRIPT_PATH] = rewrite_panorama_data(controller, append)
    return write_inline_vpk(entries)


def local_template(recipe: bytes, profile: bytes, csgo_dir: Path) -> bytes:
    """Cache only in process. Recheck archive CRCs even when the index is unchanged."""
    path = Path(csgo_dir).resolve() / "pak01_dir.vpk"
    try:
        stat = path.stat()
        header, entries = _index(path, (stat.st_size, stat.st_mtime_ns, stat.st_ino))

        def read(name):
            return vpk.read_installed_entry(path, header, entries[name])

        return _assemble(recipe, profile, read(ALERTS),
                         read(RADAR) if profile != b"controller" else None,
                         read(VOICE_SCRIPT_PATH) if profile != b"static" else None,
                         read(TEAM) if profile != b"controller" else None,
                         read(EQUIPMENT) if profile != b"controller" else None)
    except Exception as exc:
        raise ValueError(f"无法从本机 CS2 生成 POV 模板，请检查游戏文件或更新软件 ({path})：{exc}") from exc
