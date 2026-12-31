import asyncio
import json

import httpx
import pytest

from app.commentary.tts_client import (
    TTSClient,
    TTSError,
    normalize_tts_base_url,
    tts_cache_key,
    tts_is_configured,
)
from app.env_utils import TTSConfig


def test_normalize_strips_speech_suffix_and_slashes():
    assert normalize_tts_base_url("https://api.openai.com/v1/audio/speech/") == "https://api.openai.com/v1"
    assert normalize_tts_base_url("http://127.0.0.1:8000/v1/") == "http://127.0.0.1:8000/v1"
    assert normalize_tts_base_url("   ") is None


def test_tts_config_normalizes_on_validation():
    cfg = TTSConfig(base_url="http://localhost:8000/v1/audio/speech", response_format="MP3")
    assert cfg.base_url == "http://localhost:8000/v1"
    assert cfg.response_format == "mp3"
    assert TTSConfig(response_format="weird").response_format == "wav"


def test_tts_is_configured_rules():
    assert not tts_is_configured(TTSConfig())
    assert not tts_is_configured(TTSConfig(base_url="https://api.example.com/v1"))
    assert not tts_is_configured(TTSConfig(base_url="https://api.example.com/v1", api_key="****abcd"))
    assert tts_is_configured(TTSConfig(base_url="https://api.example.com/v1", api_key="sk-x"))
    # 本机 VoxCPM / vLLM-Omni 可不填密钥
    assert tts_is_configured(TTSConfig(base_url="http://127.0.0.1:8000/v1"))


def test_cache_key_changes_with_inputs():
    a = tts_cache_key(text="你好", model="m", voice="v", speed=1.0, response_format="wav")
    b = tts_cache_key(text="你好", model="m", voice="v", speed=1.1, response_format="wav")
    c = tts_cache_key(text="你好", model="m", voice="v", speed=1.0, response_format="wav")
    assert a != b and a == c


def _client_with(handler) -> TTSClient:
    return TTSClient(
        base_url="http://127.0.0.1:8000/v1",
        api_key="",
        model="VoxCPM2",
        transport=httpx.MockTransport(handler),
    )


def test_synthesize_posts_openai_shape_and_returns_audio():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, content=b"RIFF" + b"\x00" * 200, headers={"content-type": "audio/wav"})

    audio = asyncio.run(
        _client_with(handler).synthesize("测试一下", voice="narrator", speed=1.1, response_format="wav", instructions="激情")
    )
    assert audio.startswith(b"RIFF")
    assert seen["url"] == "http://127.0.0.1:8000/v1/audio/speech"
    assert seen["auth"] == "Bearer local"
    assert seen["body"] == {
        "model": "VoxCPM2",
        "input": "测试一下",
        "voice": "narrator",
        "response_format": "wav",
        "speed": 1.1,
        "instructions": "激情",
    }


def test_synthesize_omits_voice_and_default_speed_when_empty():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, content=b"x" * 128, headers={"content-type": "audio/mpeg"})

    asyncio.run(_client_with(handler).synthesize("hi", response_format="mp3"))
    assert "voice" not in seen["body"]
    assert "speed" not in seen["body"]
    assert "instructions" not in seen["body"]


@pytest.mark.parametrize(
    "status,code",
    [(401, "TTS_AUTH_FAILED"), (404, "TTS_ENDPOINT_NOT_FOUND"), (429, "TTS_RATE_LIMITED"), (500, "TTS_HTTP_ERROR"), (422, "TTS_BAD_REQUEST")],
)
def test_synthesize_maps_http_errors(status, code):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": "nope"})

    with pytest.raises(TTSError) as exc:
        asyncio.run(_client_with(handler).synthesize("hi"))
    assert exc.value.code == code


def test_synthesize_rejects_json_or_empty_success_bodies():
    def json_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": {"message": "model not found"}})

    with pytest.raises(TTSError) as exc:
        asyncio.run(_client_with(json_handler).synthesize("hi"))
    assert exc.value.code == "TTS_BAD_RESPONSE"

    def empty_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"", headers={"content-type": "audio/wav"})

    with pytest.raises(TTSError) as exc:
        asyncio.run(_client_with(empty_handler).synthesize("hi"))
    assert exc.value.code == "TTS_EMPTY_AUDIO"


def test_synthesize_maps_connection_errors():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(TTSError) as exc:
        asyncio.run(_client_with(handler).synthesize("hi"))
    assert exc.value.code == "TTS_CONNECT_FAILED"


def test_client_rejects_masked_key_and_missing_url():
    with pytest.raises(ValueError):
        TTSClient(base_url="", api_key="k", model="m")
    with pytest.raises(ValueError):
        TTSClient(base_url="https://x.test/v1", api_key="****abcd", model="m")
