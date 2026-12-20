import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import obs_director, pov_hud_manager
from app.demo_voice_hud import DemoVoiceHudBuild, DemoVoiceHudError
from app.env_utils import OBSConfig
from app.obs_director import OBSDirector, RecordingWarmupExtras
from app.pov_hud_manager import PovHudError, PovHudManager
from app.recording import plan_builder, obs_targets
from app.recording.executor import obs_recording_controller


@pytest.fixture(autouse=True)
def isolate_target_parsing(monkeypatch):
    # Entity resolution has separate integration coverage; these tests exercise
    # VPK installation/restoration using synthetic plans without real Demo files.
    monkeypatch.setattr(obs_targets, "prepare_obs_plan_targets", lambda plans, _: plans)


@pytest.mark.parametrize("hud", [False, True])
def test_persistent_killfeed_groups_protagonists_and_preserves_requested_cuts(monkeypatch, tmp_path, hud):
    installed = []
    class Manager:
        def __init__(self, _config): pass
        def install(self, **kwargs): installed.append(kwargs)
        def status(self): return {"original_gameinfo_sha256": "a" * 64}
    class Controller:
        def __init__(self, *_args): pass
        async def force_stop_recording(self): return True
    monkeypatch.setattr(pov_hud_manager, "PovHudManager", Manager)
    monkeypatch.setattr(pov_hud_manager, "restore_pov_after_cs2_exit", lambda *a, **k: {"verified": True})
    monkeypatch.setattr(obs_recording_controller, "OBSRecordingController", Controller)
    monkeypatch.setattr(plan_builder, "build_plan", lambda dto, **kwargs: SimpleNamespace(request_id=dto.request_id, demo_path=dto.demo.demo_path, segments=[
        SimpleNamespace(start_tick=int(dto.request_id)*100, end_tick=int(dto.request_id)*100+50, disabled=False,
                        target_steamid64=dto.target_player.steamid64, metadata={"obs_controller_slot": 1}),
        SimpleNamespace(start_tick=900, end_tick=999, disabled=True),
    ]))
    director = OBSDirector(OBSConfig(), str(tmp_path / "game/bin/win64/cs2.exe"))
    monkeypatch.setattr(director, "_game_root_from_cs2_exe", lambda _: tmp_path / "game")
    def launch(*args, **kwargs): raise RuntimeError("simulated launch failure")
    monkeypatch.setattr(director, "_launch_cs2", launch)
    monkeypatch.setattr(director, "_kill_cs2", lambda: None)
    monkeypatch.setattr(director, "_cleanup_cs2_artifacts", lambda: None)
    requests = [SimpleNamespace(request_id=str(i),
        demo=SimpleNamespace(demo_path=str(tmp_path/'test.dem'), demo_filename='test.dem', map_name='de_dust2'),
        target_player=SimpleNamespace(steamid64=target))
        for i, target in enumerate(['76561198386265483', '76561198386265484', '76561198386265483'])]
    asyncio.run(director.execute_plan_queue(requests, warmup=RecordingWarmupExtras(
        persistent_killfeed=True, recording_hud_enabled=hud, pov_hud_enabled=hud,
        input_hud_enabled=False, hide_clan_tags=False)))
    assert len(installed) == 2
    assert [p['persistent_killfeed_target_xuid'] for p in installed] == ['76561198386265483', '76561198386265484']
    assert installed[0]['persistent_killfeed_segments'] == [
        {'start_tick':0, 'end_tick':50}, {'start_tick':200, 'end_tick':250}]
    assert installed[1]['persistent_killfeed_segments'] == [{'start_tick':100, 'end_tick':150}]
    for package in installed:
        assert package['recording_round_banner_reset'] is True
        assert package['persistent_killfeed'] is True
        assert package['killfeed_only'] is not hud
        assert package['pov_visuals_enabled'] is hud
        assert package['hide_killfeed_clan_tags'] is False


def _active_plan(dto, **kwargs):
    return SimpleNamespace(request_id=dto.request_id, demo_path=dto.demo.demo_path, segments=[
        SimpleNamespace(disabled=False, start_tick=100, end_tick=200, segment_index=0,
                        target_steamid64="76561198000000000", metadata={"obs_controller_slot": 1}),
    ])


@pytest.mark.parametrize("stale", [False, True])
@pytest.mark.parametrize("verified", [False, True])
def test_all_effects_off_removes_stale_vpk_before_launch(monkeypatch, tmp_path, stale, verified):
    events = []

    class Manager:
        def __init__(self, _config):
            pass

        def status(self):
            return {"needs_restore": stale, "original_gameinfo_sha256": "a" * 64}

        def install(self, **_kwargs):
            assert _kwargs["recording_controller_only"]
            assert not _kwargs["pov_visuals_enabled"]
            assert _kwargs["recording_control"]["segments"]
            events.append("controller")

    def restore(*_args, **_kwargs):
        events.append("restore")
        return {"verified": verified or not stale, "error": "locked" if not verified else ""}

    class Controller:
        def __init__(self, *_args):
            pass

        async def force_stop_recording(self):
            return True

    monkeypatch.setattr(pov_hud_manager, "PovHudManager", Manager)
    monkeypatch.setattr(pov_hud_manager, "restore_pov_after_cs2_exit", restore)
    monkeypatch.setattr(obs_recording_controller, "OBSRecordingController", Controller)
    monkeypatch.setattr(plan_builder, "build_plan", _active_plan)
    director = OBSDirector(OBSConfig(), str(tmp_path / "game/bin/win64/cs2.exe"))
    monkeypatch.setattr(director, "_game_root_from_cs2_exe", lambda _: tmp_path / "game")

    def launch(*_args, **kwargs):
        events.append("launch")
        raise RuntimeError("simulated launch failure")

    monkeypatch.setattr(director, "_launch_cs2", launch)
    monkeypatch.setattr(director, "_kill_cs2", lambda: None)
    monkeypatch.setattr(director, "_cleanup_cs2_artifacts", lambda: None)
    dto = SimpleNamespace(request_id="all-off", demo=SimpleNamespace(
        demo_path=str(tmp_path / "test.dem"), demo_filename="test.dem",
    ))
    operation = director.execute_plan_queue([dto], warmup=RecordingWarmupExtras(
        pov_hud_enabled=False, recording_hud_enabled=False,
        input_hud_enabled=False, pov_voice_mode="mute",
    ))
    if stale and not verified:
        with pytest.raises(PovHudError):
            asyncio.run(operation)
        assert "launch" not in events
    else:
        asyncio.run(operation)
        assert events == (["restore"] if stale else []) + ["controller", "launch", "restore"]


@pytest.mark.parametrize("enabled", [False, True])
def test_anyhud_alone_uses_obs_vpk_lifecycle_without_pro_runtime(monkeypatch, tmp_path, enabled):
    events, installed = [], []
    class Manager:
        def __init__(self, _config): pass
        def install(self, **kwargs):
            installed.append(kwargs)
            events.append("install")
        def status(self): return {"needs_restore": False, "original_gameinfo_sha256": "a" * 64}
    class Controller:
        def __init__(self, *_args): pass
        async def force_stop_recording(self): return True
    monkeypatch.setattr(pov_hud_manager, "PovHudManager", Manager)
    monkeypatch.setattr(pov_hud_manager, "restore_pov_after_cs2_exit",
        lambda *a, **k: events.append("restore") or {"verified": True})
    monkeypatch.setattr(obs_recording_controller, "OBSRecordingController", Controller)
    monkeypatch.setattr(plan_builder, "build_plan", _active_plan)
    director = OBSDirector(OBSConfig(), str(tmp_path / "game/bin/win64/cs2.exe"))
    monkeypatch.setattr(director, "_game_root_from_cs2_exe", lambda _: tmp_path / "game")
    def simulated_launch(*_args, **kwargs):
        events.append("launch")
        raise RuntimeError("simulated; no game is started")
    monkeypatch.setattr(director, "_launch_cs2", simulated_launch)
    monkeypatch.setattr(director, "_kill_cs2", lambda: None)
    monkeypatch.setattr(director, "_cleanup_cs2_artifacts", lambda: None)
    dto = SimpleNamespace(request_id="layout-only", demo=SimpleNamespace(
        demo_path=str(tmp_path / "test.dem"), demo_filename="test.dem"))
    asyncio.run(director.execute_plan_queue([dto], warmup=RecordingWarmupExtras(
        anyhud={"version": 2, "enabled": enabled, "components": {"radar": {"visible": False}}},
        pov_hud_enabled=False, recording_hud_enabled=False, input_hud_enabled=False, pov_voice_mode="mute")))
    if enabled:
        assert events == ["install", "launch", "restore"]
        assert installed[0]["anyhud_layout"]["components"]["radar"]["visible"] is False
        assert installed[0]["pov_visuals_enabled"] is False
        assert installed[0]["combat_stats_enabled"] is False
        assert installed[0]["input_hud_enabled"] is False
    else:
        assert events == ["install", "launch", "restore"]
        assert installed[0]["recording_controller_only"] and installed[0]["anyhud_layout"] is None


def test_anyhud_only_manager_builds_real_free_template_and_restores_files(monkeypatch, tmp_path, hud_game):
    from app.demo_voice_hud import VOICE_SCRIPT_PATH, read_inline_vpk
    from app.panorama_resource import rewrite_panorama_data
    monkeypatch.setattr(pov_hud_manager.sys, "platform", "win32")
    monkeypatch.setattr(pov_hud_manager, "is_cs2_running", lambda: False)
    monkeypatch.setattr(pov_hud_manager, "load_input_report", lambda _: pytest.fail("no input parsing for AnyHUD-only"))
    monkeypatch.setattr(pov_hud_manager, "build_demo_voice_hud_vpk", lambda *a, **k: pytest.fail("no POV payload for AnyHUD-only"))
    cs2 = tmp_path / "game/bin/win64/cs2.exe"
    cs2.parent.mkdir(parents=True)
    cs2.write_bytes(b"fake-test-exe")
    csgo = tmp_path / "game/csgo"
    csgo.mkdir()
    original = b"FileSystem\n{\n SearchPaths\n {\n Game csgo\n }\n}\n"
    (csgo / "gameinfo.gi").write_bytes(original)
    (csgo / "pak01_dir.vpk").write_bytes((hud_game / "pak01_dir.vpk").read_bytes())
    manager = PovHudManager(SimpleNamespace(cs2_path=str(cs2)))
    monkeypatch.setattr(manager, "get_backup_dir", lambda: tmp_path / "backup")
    monkeypatch.setattr(manager, "get_project_pov_dir", lambda: Path(__file__).resolve().parents[2] / "pov")
    manager.install(map_name="de_dust2", demo_path=tmp_path / "sample.dem", require_demo_hud=True,
        pov_visuals_enabled=False, killfeed_only=True, voice_mode="mute", input_hud_enabled=False,
        anyhud_layout={"version": 2, "components": {"radar": {"placement": {"x": .2, "y": .3, "scale": 1.25}}}})
    blocks = []
    rewrite_panorama_data(read_inline_vpk((csgo / "pov.vpk").read_bytes())[VOICE_SCRIPT_PATH],
        lambda data: blocks.append(data) or data)
    assert blocks[0].count(b"/* INSIGHT_ANYHUD_BEGIN */") == 1
    assert b'"scale":1.25' in blocks[0]
    assert manager.restore()["verified"]
    assert not (csgo / "pov.vpk").exists()
    assert (csgo / "gameinfo.gi").read_bytes() == original


@pytest.mark.parametrize("pov_enabled", [True, False])
@pytest.mark.parametrize("failure", [None, "restore", "install"])
def test_queue_restores_before_next_demo_and_never_launches_failed_package(
    monkeypatch, tmp_path, pov_enabled, failure,
):
    events = []
    installed = []

    class Manager:
        def __init__(self, _config):
            pass

        def install(self, **kwargs):
            index = len(installed)
            events.append(f"install{index}")
            installed.append(kwargs)
            if index == 1 and failure == "install":
                raise PovHudError("VPK file locked")

        def status(self):
            return {"original_gameinfo_sha256": "a" * 64}

    def restore(*_args, **_kwargs):
        events.append("restore")
        return {"verified": failure != "restore", "error": "restore failed"}

    class Controller:
        def __init__(self, *_args):
            pass

        async def force_stop_recording(self):
            return True

    monkeypatch.setattr(pov_hud_manager, "PovHudManager", Manager)
    monkeypatch.setattr(pov_hud_manager, "restore_pov_after_cs2_exit", restore)
    monkeypatch.setattr(obs_recording_controller, "OBSRecordingController", Controller)
    monkeypatch.setattr(plan_builder, "build_plan", _active_plan)
    director = OBSDirector(OBSConfig(), str(tmp_path / "game/bin/win64/cs2.exe"))
    monkeypatch.setattr(director, "_game_root_from_cs2_exe", lambda _: tmp_path / "game")

    def launch(demo, _warmup, **kwargs):
        events.append(f"launch:{demo.name}")
        # A launch failure is a supported path to the next demo group. It avoids
        # involving OBS/game automation while exercising the real queue loop.
        raise RuntimeError("simulated launch failure")

    monkeypatch.setattr(director, "_launch_cs2", launch)
    monkeypatch.setattr(director, "_kill_cs2", lambda: events.append("shutdown"))
    monkeypatch.setattr(director, "_cleanup_cs2_artifacts", lambda: None)
    requests = [
        SimpleNamespace(
            request_id=str(index),
            demo=SimpleNamespace(
                demo_path=str(tmp_path / f"{name}.dem"),
                demo_filename=f"{name}.dem", map_name=name,
            ),
        )
        for index, name in enumerate(["de_dust2", "de_mirage"])
    ]
    operation = director.execute_plan_queue(requests, warmup=RecordingWarmupExtras(
        pov_hud_enabled=pov_enabled, recording_hud_enabled=True, pov_voice_mode="all",
    ))
    if failure:
        with pytest.raises(PovHudError, match="de_mirage.dem"):
            asyncio.run(operation)
        assert "launch:de_mirage.dem" not in events
    else:
        assert len(asyncio.run(operation)) == 2
        assert events[:7] == [
            "install0", "launch:de_dust2.dem", "shutdown", "restore",
            "install1", "launch:de_mirage.dem", "shutdown",
        ]
    assert events[-1] == "restore"
    for index, kwargs in enumerate(installed):
        assert kwargs["demo_path"] == Path(requests[index].demo.demo_path)
        assert kwargs["map_name"] == requests[index].demo.map_name
        assert kwargs["voice_mode"] == "all"
        assert kwargs["require_demo_hud"] is True
        assert kwargs["pov_visuals_enabled"] is pov_enabled


@pytest.mark.parametrize("pov_enabled", [True, False])
@pytest.mark.parametrize("failure", [None, "build", "template"])
def test_manager_replaces_demo_package_and_rejects_static_fallback(
    monkeypatch, tmp_path, pov_enabled, failure,
):
    monkeypatch.setattr(pov_hud_manager.sys, "platform", "win32")
    monkeypatch.setattr(pov_hud_manager, "is_cs2_running", lambda: False)
    monkeypatch.setattr(pov_hud_manager, "load_input_report", lambda _path: {})
    # The lifecycle fixture has synthetic VPK bytes, not a game radio archive.
    monkeypatch.setattr("app.pov_radio_audio.bind_pov_game_resources", lambda vpk, **kwargs: vpk)
    cs2 = tmp_path / "game/bin/win64/cs2.exe"
    cs2.parent.mkdir(parents=True)
    cs2.write_bytes(b"exe")
    csgo = tmp_path / "game/csgo"
    csgo.mkdir()
    original = b"FileSystem\n{\n SearchPaths\n {\n Game csgo\n }\n}\n"
    (csgo / "gameinfo.gi").write_bytes(original)
    assets = tmp_path / "assets"
    assets.mkdir()
    for name in ["pov_default.vpk", "pov_voice_template.vpk", "pov_advanced_playback_template.vpk"]:
        (assets / name).write_bytes(b"static")
    manager = PovHudManager(SimpleNamespace(cs2_path=str(cs2)))
    monkeypatch.setattr(manager, "get_backup_dir", lambda: tmp_path / "backup")
    monkeypatch.setattr(manager, "get_project_pov_dir", lambda: assets)
    monkeypatch.setattr(manager, "_local_hud", lambda path: path.read_bytes())

    def build(demo, _template, **_kwargs):
        if demo.stem == "de_mirage" and failure == "build":
            raise DemoVoiceHudError("payload failed")
        return DemoVoiceHudBuild(
            vpk_bytes=demo.name.encode(), voice_packets=1, speakers=1, intervals=1,
            location_changes=0, payload_bytes=1, location_parse_failed=0,
            radar_map=demo.stem,
        )

    monkeypatch.setattr(pov_hud_manager, "build_demo_voice_hud_vpk", build)
    first = tmp_path / "de_dust2.dem"
    second = tmp_path / "de_mirage.dem"
    manager.install(map_name=first.stem, demo_path=first, pov_visuals_enabled=pov_enabled, require_demo_hud=True)
    assert (csgo / "pov.vpk").read_bytes() == b"de_dust2.dem"
    if failure == "template":
        manager.get_voice_hud_template_path(pov_visuals_enabled=pov_enabled).unlink()
    if failure:
        with pytest.raises(PovHudError, match="Demo HUD"):
            manager.install(map_name=second.stem, demo_path=second, pov_visuals_enabled=pov_enabled, require_demo_hud=True)
        assert not (csgo / "pov.vpk").exists()
        assert (csgo / "gameinfo.gi").read_bytes() == original
    else:
        manager.install(map_name=second.stem, demo_path=second, pov_visuals_enabled=pov_enabled, require_demo_hud=True)
        assert (csgo / "pov.vpk").read_bytes() == b"de_mirage.dem"
        assert manager.restore()["verified"]
        assert (csgo / "gameinfo.gi").read_bytes() == original
