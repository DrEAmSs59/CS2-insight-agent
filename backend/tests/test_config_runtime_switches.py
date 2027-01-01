"""PUT /api/config 的录制选项回归测试。"""

import asyncio
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from app.api import config as config_api
from app.env_utils import AppConfig, OBSConfig


def _round_trip(monkeypatch, payload: config_api.ConfigPayload, *, initial: AppConfig | None = None) -> AppConfig:
    cfg = initial or AppConfig(obs=OBSConfig())
    saved: list[AppConfig] = []
    monkeypatch.setattr(config_api, "load_config", lambda: cfg)
    monkeypatch.setattr(config_api, "save_config", lambda updated: saved.append(updated))
    asyncio.run(config_api.update_config(payload))
    assert saved, "update_config 必须落盘"
    return saved[-1]


def test_recording_skybox_is_independent_and_defaults_to_original():
    cfg = AppConfig(obs=OBSConfig())

    assert cfg.recording_skybox == "default"
    assert cfg.experimental.pov_enabled is False


def test_recording_skybox_survives_the_round_trip(monkeypatch):
    payload = config_api.ConfigPayload(recording_skybox="cartoon3")

    assert _round_trip(monkeypatch, payload).recording_skybox == "cartoon3"


def test_unknown_recording_skybox_is_rejected(monkeypatch):
    payload = config_api.ConfigPayload(recording_skybox="unknown")

    with pytest.raises(HTTPException) as exc_info:
        _round_trip(monkeypatch, payload)
    assert exc_info.value.status_code == 422


def test_recording_map_material_defaults_to_original():
    cfg = AppConfig(obs=OBSConfig())

    assert cfg.recording_map_material == "default"
    assert cfg.recording_weather_effect == "default"


def test_recording_map_material_survives_the_round_trip(monkeypatch):
    payload = config_api.ConfigPayload(recording_map_material="waxed_reflection")

    assert _round_trip(monkeypatch, payload).recording_map_material == "waxed_reflection"


def test_unknown_recording_map_material_is_rejected(monkeypatch):
    payload = config_api.ConfigPayload(recording_map_material="chrome")

    with pytest.raises(HTTPException) as exc_info:
        _round_trip(monkeypatch, payload)
    assert exc_info.value.status_code == 422


def test_recording_weather_effect_survives_the_round_trip(monkeypatch):
    payload = config_api.ConfigPayload(recording_weather_effect="rain")

    assert _round_trip(monkeypatch, payload).recording_weather_effect == "rain"


def test_recording_weather_effect_and_wax_round_trip_together(monkeypatch):
    saved = _round_trip(monkeypatch, config_api.ConfigPayload(
        recording_map_material="waxed_reflection", recording_weather_effect="rain",
    ))
    assert saved.recording_map_material == "waxed_reflection"
    assert saved.recording_weather_effect == "rain"


def test_per_map_scenes_survive_config_reload_and_explicit_reset(monkeypatch, tmp_path):
    from app import env_utils
    cfg_path = tmp_path / "test-config.json"
    monkeypatch.setattr(env_utils, "resolve_config_path", lambda: cfg_path)
    assert AppConfig().recording_map_overrides == {}
    original = {"recording_weather_effect": "default", "recording_map_material": "default"}
    soaked = {"recording_weather_effect": "fx2.rain.soaked.100",
             "recording_map_material": "waxed_reflection_strong"}
    sand = {**original, "recording_weather_effect": "fx2.sand.dry.000"}
    saved = _round_trip(monkeypatch, config_api.ConfigPayload(
        recording_weather_effect="fx2.rain.dry.000",
        recording_map_overrides={"Mirage": original, "DE_DUST2": soaked, "maps/de_nuke.vpk": sand},
    ))
    env_utils.save_config(saved)
    loaded = env_utils.load_config()
    expected = {"de_mirage": original, "de_dust2": soaked, "de_nuke": sand}
    assert loaded.recording_map_overrides == expected
    changed = _round_trip(monkeypatch, config_api.ConfigPayload(recording_weather_effect="rain"), initial=loaded)
    assert changed.recording_map_overrides == expected
    cleared = _round_trip(monkeypatch, config_api.ConfigPayload(recording_map_overrides={}), initial=changed)
    assert cleared.recording_map_overrides == {}
    assert cleared.recording_weather_effect == "rain"


@pytest.mark.parametrize("bad", [
    {"recording_weather_effect": "default"},
    {"recording_weather_effect": "fx2.day.dry.000.dyn", "recording_map_material": "default"},
    {"recording_weather_effect": "fx2.sand.wet.100", "recording_map_material": "default"},
    {"recording_weather_effect": "rain", "recording_map_material": "snow_ground"},
    {"recording_weather_effect": "rain", "recording_map_material": "default", "fps": 120},
])
def test_bad_recording_map_override_fails_before_saving(monkeypatch, bad):
    with pytest.raises(HTTPException) as error:
        _round_trip(monkeypatch, config_api.ConfigPayload(recording_map_overrides={"de_train": bad}))
    assert error.value.status_code == 422


def test_map_override_duplicate_aliases_rejected(monkeypatch):
    original = {"recording_weather_effect": "default", "recording_map_material": "default"}
    with pytest.raises(HTTPException) as error:
        _round_trip(monkeypatch, config_api.ConfigPayload(recording_map_overrides={
            "de_dust2": original, "dust2": original,
        }))
    assert error.value.status_code == 422
