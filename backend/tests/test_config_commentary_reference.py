import asyncio

from app.api import config as config_api
from app.commentary import style_reference as sr
from app.env_utils import AppConfig, TTSConfig


def test_fetch_endpoint_saves_reference_text(monkeypatch):
    cfg = AppConfig()
    cfg.tts = TTSConfig(base_url="https://api.example.test/v1", api_key="sk-secret-1234")
    saved = {}
    monkeypatch.setattr(config_api, "load_config", lambda: cfg)
    monkeypatch.setattr(config_api, "save_config", lambda c: saved.setdefault("cfg", c))

    async def fake_fetch(url, language, **kw):
        return {"text": "ONE! TWO! DJHB!", "lang": "en", "auto": True, "video_id": "abcdefghijk"}

    monkeypatch.setattr(sr, "fetch_youtube_transcript", fake_fetch)
    out = asyncio.run(config_api.fetch_commentary_reference(config_api.CommentaryReferenceFetchBody(url="https://youtu.be/abcdefghijk", language="en")))
    assert out["ok"] is True and out["chars"] == 15 and out["lang"] == "en"
    assert saved["cfg"].tts.style_reference_text == "ONE! TWO! DJHB!"
    assert saved["cfg"].tts.style_reference_url == "https://youtu.be/abcdefghijk"
    assert saved["cfg"].tts.api_key == "sk-secret-1234"


def test_fetch_endpoint_reports_typed_failure(monkeypatch):
    monkeypatch.setattr(config_api, "load_config", lambda: AppConfig())
    monkeypatch.setattr(config_api, "save_config", lambda c: (_ for _ in ()).throw(AssertionError("must not save")))

    async def fail(url, language, **kw):
        raise sr.StyleReferenceError("EMPTY_TRANSCRIPT", "nothing came back")

    monkeypatch.setattr(sr, "fetch_youtube_transcript", fail)
    out = asyncio.run(config_api.fetch_commentary_reference(config_api.CommentaryReferenceFetchBody(url="https://youtu.be/abcdefghijk")))
    assert out == {"ok": False, "code": "EMPTY_TRANSCRIPT", "detail": "nothing came back"}
