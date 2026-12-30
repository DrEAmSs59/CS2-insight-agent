import asyncio

from app.api import config as config_api
from app.env_utils import AppConfig, TTSConfig


def _install_fake_config(monkeypatch, cfg: AppConfig):
    saved = {}
    monkeypatch.setattr(config_api, "load_config", lambda: cfg)
    monkeypatch.setattr(config_api, "ensure_cs2_path", lambda c: c)

    def fake_save(c):
        saved["cfg"] = c

    monkeypatch.setattr(config_api, "save_config", fake_save)
    return saved


def test_get_config_masks_tts_key(monkeypatch):
    cfg = AppConfig()
    cfg.tts = TTSConfig(base_url="https://api.example.test/v1", api_key="sk-secret-1234", model="tts-1")
    _install_fake_config(monkeypatch, cfg)
    data = config_api.get_config()
    assert data["tts"]["api_key"] == "****1234"
    assert data["tts"]["base_url"] == "https://api.example.test/v1"
    assert data["tts"]["voice_en"] == ""


def test_update_config_keeps_saved_tts_key_when_blank_or_masked(monkeypatch):
    cfg = AppConfig()
    cfg.tts = TTSConfig(base_url="https://old.test/v1", api_key="sk-keep", model="tts-1", voice="a")
    _install_fake_config(monkeypatch, cfg)

    payload = config_api.ConfigPayload(tts=TTSConfig(base_url="https://new.test/v1", api_key="****keep", model="VoxCPM2", voice="b", voice_en="c", speed=1.2))
    asyncio.run(config_api.update_config(payload))
    assert cfg.tts.api_key == "sk-keep"
    assert cfg.tts.base_url == "https://new.test/v1"
    assert cfg.tts.model == "VoxCPM2" and cfg.tts.voice == "b" and cfg.tts.voice_en == "c" and cfg.tts.speed == 1.2

    payload = config_api.ConfigPayload(tts=TTSConfig(base_url="https://new.test/v1", api_key="sk-new", model="VoxCPM2"))
    asyncio.run(config_api.update_config(payload))
    assert cfg.tts.api_key == "sk-new"


def test_test_tts_reports_unconfigured(monkeypatch):
    cfg = AppConfig()
    _install_fake_config(monkeypatch, cfg)
    out = asyncio.run(config_api.test_tts_connection())
    assert out["ok"] is False and "接口地址" in out["detail"]

    cfg.tts = TTSConfig(base_url="https://api.example.test/v1", api_key="****abcd")
    out = asyncio.run(config_api.test_tts_connection())
    assert out["ok"] is False and "脱敏" in out["detail"]

    cfg.tts = TTSConfig(base_url="https://api.example.test/v1")
    out = asyncio.run(config_api.test_tts_connection())
    assert out["ok"] is False and "密钥" in out["detail"]


def test_test_tts_synthesizes_sample(monkeypatch):
    cfg = AppConfig()
    cfg.locale = "en"
    cfg.tts = TTSConfig(base_url="http://127.0.0.1:8000/v1", voice="zh-voice", voice_en="en-voice")
    _install_fake_config(monkeypatch, cfg)

    from app.commentary import tts_client as tc

    captured = {}

    class _FakeClient:
        def __init__(self, *a, **k):
            pass

        @classmethod
        def from_config(cls, cfg, **kwargs):
            return cls()

        async def synthesize(self, text, **kwargs):
            captured["text"] = text
            captured.update(kwargs)
            return b"x" * 300

    monkeypatch.setattr(tc, "TTSClient", _FakeClient)
    out = asyncio.run(config_api.test_tts_connection())
    assert out["ok"] is True and out["bytes"] == 300
    assert captured["text"].startswith("Commentary")
    assert captured["voice"] == "en-voice"
