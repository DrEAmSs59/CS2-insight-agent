"""Exercise actual queue grouping without starting CS2 or OBS."""
import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import env_utils, mapfx_assets, mapfx_download, pov_hud_manager
from app.obs_director import OBSDirector, RecordingWarmupExtras
from app.recording import api, mapfx, obs_targets, plan_builder
from app.recording.models import RecordingRequestDTO

SOAKED = "fx2.rain.soaked.100"
SAND = "fx2.sand.dry.000"
WAX = "waxed_reflection_strong"
FOG = "fx2.rain.dry.000"


def scene(weather="default", material="default"):
    return {"recording_weather_effect": weather, "recording_map_material": material}


def queue(tmp_path, *names):
    requests = []
    for i, name in enumerate(names):
        source = tmp_path / f"{name}-{i}.dem"
        source.write_bytes(b"synthetic")
        value = RecordingRequestDTO.model_validate({
            "request_id": f"id-{i}", "request_type": "timeline_kill", "source_type": "kill",
            "demo": {"demo_path": str(source), "demo_filename": source.name, "map_name": name,
                     "tick_rate": 64, "first_tick": 0, "demo_end_tick": 6400, "final_round": 1,
                     "final_round_start_tick": 0, "final_round_end_tick": 6400},
            "target_player": {"name": "Player A", "steamid64": "76561198000000001"}})
        requests.append(value)
    return requests


@pytest.fixture
def pack(monkeypatch):
    info = dict(scene_layers=True, sand_supported=True, dynamic_shadows_supported=True,
                soaked_supported=True, root=None)
    monkeypatch.setattr(mapfx, "_local_pack", lambda _: info)
    monkeypatch.setattr(pov_hud_manager, "_detect_chroma_demo_map_name",
                        lambda path: Path(path).stem.split("-")[0])
    return info


def test_preflight_is_read_only_uses_library_cache_and_preserves_repeat_order(pack, tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    monkeypatch.setattr(api, "resolve_config_path", lambda: config)
    monkeypatch.setattr(env_utils, "detect_cs2_path", lambda: "")
    monkeypatch.setattr(api, "load_config", lambda: pytest.fail("would initialize a config"))
    requests = queue(tmp_path, "de_dust2", "de_train")
    requests[1].demo.demo_path = "formerly-external.dem"
    requests[1].demo.map_name = "de_mirage"
    requests.append(requests[0].model_copy(update={"request_id": "last"}))
    db = SimpleNamespace(get_demo_by_path=AsyncMock(side_effect=lambda name:
        {"cached_path": str(tmp_path / "de_train-1.dem")} if name.startswith("formerly-") else None),
        get_demo_by_cached_path=AsyncMock(return_value=None))
    monkeypatch.setattr(api, "demo_db", db)
    app = FastAPI()
    app.include_router(api.router)
    client = TestClient(app)
    body = {"requests": [v.model_dump(mode="json") for v in requests], "weather": {"id": FOG}}
    def inspect():
        response = client.post("/api/recording/mapfx/preflight", json=body)
        assert response.status_code == 200
        return response.json()["items"]
    original = inspect()
    assert db.get_demo_by_path.await_count == 2
    assert [v["map_name"] for v in original] == ["de_dust2", "de_train", "de_dust2"]
    assert [v["reason_code"] for v in original] == [None, "unsupported_weather", None]
    body["map_overrides"] = {"train": scene()}
    fixed = inspect()
    assert all(v["reason"] is None for v in fixed)
    assert [v["recording_weather_effect"] for v in fixed] == [FOG, "default", FOG]
    assert [v["overridden"] for v in fixed] == [False, True, False]
    del body["map_overrides"]
    assert inspect() == original
    assert not config.exists()


@pytest.mark.parametrize("weather,capability,code", [
    (SOAKED, "soaked_supported", "soaked"),
    (SAND, "sand_supported", "sand"),
    (FOG, "scene_layers", "layers"),
])
def test_old_pack_conflicts_only_apply_to_selected_layers(pack, weather, capability, code):
    pack[capability] = False
    check = mapfx.MapFxBatch("", mapfx.SceneSelection(weather),
                             {"de_mirage": scene("rain"), "de_train": scene()})
    assert check.inspect("de_dust2")["reason_code"] == code
    assert check.inspect("de_mirage")["reason_code"] is None
    assert check.inspect("de_train")["reason_code"] is None
    assert check.inspect("unknown")["reason_code"] == "unknown_map"


def test_supported_material_only_and_missing_pack_are_distinct(pack):
    batch = mapfx.MapFxBatch("", mapfx.SceneSelection("default", WAX), {})
    assert batch.inspect("de_overpass")["reason"] is None
    assert batch.inspect("de_train")["reason_code"] == "unsupported_material"
    pack.update(error="missing_pack")
    check = mapfx.MapFxBatch("", mapfx.SceneSelection(), {"de_dust2": scene(SAND)})
    assert check.inspect("de_overpass")["reason"] is None
    assert check.inspect("de_dust2")["reason_code"] == "missing_pack"


def test_explicit_original_and_unknown_fallback_do_not_require_a_pack(tmp_path, monkeypatch):
    monkeypatch.setattr(mapfx_assets, "installed", lambda: pytest.fail("vanilla must not require a pack"))
    monkeypatch.setattr(mapfx_download, "remote_version", lambda: pytest.fail("unexpected network check"))
    check = mapfx.MapFxBatch("", mapfx.SceneSelection(SOAKED), {"de_train": scene(), "unknown": scene()})
    assert check.resolve(tmp_path / "missing.dem")[1] == mapfx.SceneSelection()
    assert check.inspect("de_train")["reason"] is None


@pytest.mark.parametrize("names", [
    ("de_dust2", "de_train", "de_dust2"),
    ("de_train", "de_mirage", "de_train"),
])
def test_obs_mixed_vpk_restore_and_launch_settings(pack, tmp_path, monkeypatch, names):
    events = []
    current = []
    class Manager:
        def __init__(self, _cfg):
            pass
        def status(self):
            return {"original_gameinfo_sha256": "a" * 64}
        def install(self, **kw):
            assert not current
            current.append((kw["map_name"], kw["weather_effect_id"], kw["map_material_id"]))

    def restore(*args, **kwargs):
        current.clear()
        return {"verified": True}

    def launch(path, warmup, **kw):
        name = path.stem.split("-")[0]
        events.append((name, warmup.weather_effect_id, warmup.map_material_id, list(current)))
        raise RuntimeError("simulated launch failure")

    monkeypatch.setattr(env_utils, "load_config", env_utils.AppConfig)
    monkeypatch.setenv("CS2_INSIGHT_PANORAMA_FAST_PATH", "0")
    monkeypatch.setattr(pov_hud_manager, "PovHudManager", Manager)
    monkeypatch.setattr(pov_hud_manager, "restore_pov_after_cs2_exit", restore)
    monkeypatch.setattr(plan_builder, "build_plan", lambda *_a, **kw: None)
    monkeypatch.setattr(obs_targets, "prepare_obs_plan_targets", lambda p, _: p)
    director = OBSDirector(env_utils.OBSConfig(), str(tmp_path / "disabled.exe"))
    monkeypatch.setattr(director, "_launch_cs2", launch)
    monkeypatch.setattr(director, "_kill_cs2", lambda: None)
    monkeypatch.setattr(director, "_cleanup_cs2_artifacts", lambda: None)
    sources = queue(tmp_path, *names)
    warmup = RecordingWarmupExtras(weather_effect_id=SOAKED, map_material_id=WAX)
    base = mapfx.SceneSelection(SOAKED, WAX)
    with pytest.raises(mapfx.SceneConflict, match="de_train"):
        asyncio.run(director.execute_plan_queue(sources, warmup=warmup,
                                               mapfx_batch=mapfx.MapFxBatch("", base, {})))
    assert not events and not current
    overrides = {"de_train": scene(), "de_mirage": scene(SAND)}
    asyncio.run(director.execute_plan_queue(sources, warmup=warmup,
                                           mapfx_batch=mapfx.MapFxBatch("", base, overrides)))
    expected = {"de_train": ("default", "default"), "de_dust2": (SOAKED, WAX), "de_mirage": (SAND, "default")}
    assert events == [(key, *expected[key], [] if key == "de_train" else [(key, *expected[key])]) for key in names]
    assert not current
    assert warmup.weather_effect_id == SOAKED and warmup.map_material_id == WAX



@pytest.mark.parametrize("effect", [SOAKED, SAND])
def test_playback_preflight_reuses_library_map_without_writes(monkeypatch, tmp_path, effect):
    from app.features.demo_playback import api as playback

    demo = tmp_path / "working.dem"
    demo.write_bytes(b"sample")
    source = tmp_path / "original.dem"
    row = {"path": str(source), "cached_path": str(demo)}
    cfg = env_utils.AppConfig(recording_map_material="rain_puddles", recording_weather_effect=effect,
                              recording_map_overrides={"de_mirage": scene()})
    monkeypatch.setattr(playback, "load_config", lambda: cfg)
    monkeypatch.setattr(playback, "ensure_cs2_path", lambda value: value)
    monkeypatch.setattr(playback.demo_playback_service, "preflight", lambda _: {"ok": True})
    monkeypatch.setattr(playback, "list_skybox_resources", lambda: [])
    monkeypatch.setattr(playback.demo_db, "get_demo_by_id", AsyncMock(return_value=row))
    monkeypatch.setattr(playback.demo_db, "get_demo_by_path", AsyncMock(return_value=None))
    monkeypatch.setattr(playback.demo_db, "get_demo_by_cached_path", AsyncMock(return_value=None))
    monkeypatch.setattr(playback, "_detect_chroma_demo_map_name",
                        lambda path: "de_mirage" if path == demo else pytest.fail("uncached demo"))
    for kwargs in ({"demo_id": 3}, {"path": str(demo)}):
        result = asyncio.run(playback.demo_playback_preflight(**kwargs))
        assert result["map_name"] == "de_mirage"
        assert result["recording_map_overrides"] == cfg.recording_map_overrides
        assert result["recording_map_material"] == "default"
        assert result["recording_weather_effect"] == effect
    assert demo.read_bytes() == b"sample" and not source.exists()
