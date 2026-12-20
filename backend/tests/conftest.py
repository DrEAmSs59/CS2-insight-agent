import pytest


@pytest.fixture
def hud_game(tmp_path):
    """Minimal synthetic stock resources. No installed game needed for unit tests."""
    from app.pov_local import ALERTS, RADAR, TEAM, EQUIPMENT, VOICE_SCRIPT_PATH, script_envelope, write_inline_vpk
    from app.sound_resource_kv3 import encode

    root = tmp_path / "fixture-csgo"
    root.mkdir()
    layout = {"m_AST": {"m_pRoot": {"vecChildren": [
        {"eType": "STYLES", "vecChildren": [{"child": {"name": "panorama/styles/hud/hudalerts.vcss"}}]},
        {"eType": "PANEL", "name": "CSGOHudAlerts", "test": "preserve"},
    ]}}}
    selectors = (".PI_Text", "#Radar", "#Radar__Square", "#Radar__Square--Inner",
                 "#Radar__Square--InnerTransform", "#Radar__Square--Border", ".PI_Above", ".PI_Below",
                 "#DirectionalIndicator", "#RI_BombDefuserPackage,#TI_TowerPackage", "#BombPlantedIcon",
                 "#BombPlantedIconMedium", "#BombPlantedIconFast", "#CreateBombPack", ".BombZone_OnMap")
    css = "@define Radar_VisSize_Square: 350px;@define Radar_Overlay_Square: 310px;"
    css += "".join(name + "{width:20px;}" for name in selectors)
    def style(*names):
        text = "@define Test: 1;" + "".join(n + "{width:1px;}" for n in names)
        return script_envelope(text.encode())

    (root / "pak01_dir.vpk").write_bytes(write_inline_vpk({
        TEAM: style(".Avatar__SpectateTarget #AvatarImage", ".Avatar__SpectateTarget .AvatarL_BG",
                    ".SHOW-EQUIPINFO .AvatarL_BG", ".SHOW-EQUIPINFO .healthbar-container",
                    ".dead #AvatarL__ImageBG", ".AvatarL__name",
                    ".healthbar-container .healthbar__health-number Label", "#PlayerCount"),
        EQUIPMENT: style(".SHOW-EQUIPINFO .equipinfo-root",
                         ".SHOW-EQUIPINFO .equipinfo__bg-container,#ScoreAndTimeAndBomb .equipinfo__bg-container",
                         ".Avatar__SpectateTarget .equipinfo__bg-container .equipinfo__bg"),
        ALERTS: script_envelope(encode(layout, bytes(16))).replace(b"DATA", b"LaCo", 1),
        RADAR: script_envelope(bytes(6) + css.encode()),
        VOICE_SCRIPT_PATH: script_envelope(b"var HudDemoController; // GetDemoControllerState"),
    }))
    return root
