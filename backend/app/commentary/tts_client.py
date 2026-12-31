"""OpenAI 兼容语音合成客户端：``POST {base_url}/audio/speech``。

与 AI 锐评一样只认「OpenAI 兼容接口」，不绑定具体厂商：
- 本地 VoxCPM（``vllm-omni`` 暴露的 ``/v1/audio/speech``）
- OpenAI ``tts-1`` / ``gpt-4o-mini-tts``
- 其它实现了同一接口的云端 / 本地网关
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from typing import Any, Optional

import httpx

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "tts-1"


class TTSError(Exception):
    """语音合成失败；``code`` 为稳定错误码，``detail`` 为可选的人类可读补充。"""

    def __init__(self, code: str, detail: str = ""):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)


def normalize_tts_base_url(base_url: Optional[str]) -> Optional[str]:
    """去掉用户顺手贴上的 ``/audio/speech`` 后缀，避免请求路径重复。"""
    raw = (base_url or "").strip()
    if not raw:
        return None
    raw = raw.rstrip("/")
    for suffix in ("/audio/speech", "/speech"):
        if raw.endswith(suffix):
            raw = raw[: -len(suffix)].rstrip("/")
    return raw or None


def tts_base_url_is_local_host(base_url: Optional[str]) -> bool:
    from ..env_utils import llm_base_url_is_local_host

    return llm_base_url_is_local_host(base_url)


def tts_is_configured(cfg: Any) -> bool:
    """有可用的接口地址，且（非本机地址时）填写了真实密钥。"""
    base_url = normalize_tts_base_url(getattr(cfg, "base_url", None))
    if not base_url:
        return False
    key = (getattr(cfg, "api_key", "") or "").strip()
    if key.startswith("****"):
        return False
    if key:
        return True
    return tts_base_url_is_local_host(base_url)


def tts_cache_key(*, text: str, model: str, voice: str, speed: float, response_format: str, instructions: str = "") -> str:
    h = hashlib.sha1()
    for part in (text, model, voice, f"{float(speed):.3f}", response_format, instructions):
        h.update(part.encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


def _error_code_for_status(status: int) -> str:
    if status in (401, 403):
        return "TTS_AUTH_FAILED"
    if status == 404:
        return "TTS_ENDPOINT_NOT_FOUND"
    if status == 429:
        return "TTS_RATE_LIMITED"
    if status in (400, 422):
        return "TTS_BAD_REQUEST"
    return "TTS_HTTP_ERROR"


class TTSClient:
    """最小可用的 ``/audio/speech`` 客户端，返回音频字节。"""

    def __init__(
        self,
        base_url: Optional[str],
        api_key: str,
        model: str,
        *,
        timeout_seconds: float = 90.0,
        max_concurrency: int = 2,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        bu = normalize_tts_base_url(base_url)
        if not bu:
            raise ValueError("TTSClient: base_url is required")
        key = (api_key or "").strip()
        if key.startswith("****"):
            raise ValueError("TTSClient: masked api_key")
        if not key and tts_base_url_is_local_host(bu):
            key = "local"
        self._base_url = bu
        self._api_key = key
        self._model = (model or "").strip() or DEFAULT_MODEL
        self._timeout = float(timeout_seconds)
        self._sem = asyncio.Semaphore(max(1, int(max_concurrency)))
        self._transport = transport

    @classmethod
    def from_config(cls, cfg: Any, **kwargs: Any) -> "TTSClient":
        return cls(
            base_url=getattr(cfg, "base_url", None),
            api_key=getattr(cfg, "api_key", "") or "",
            model=getattr(cfg, "model", "") or "",
            **kwargs,
        )

    @property
    def model(self) -> str:
        return self._model

    @property
    def speech_url(self) -> str:
        return f"{self._base_url}/audio/speech"

    def _client(self) -> httpx.AsyncClient:
        if self._transport is not None:
            return httpx.AsyncClient(transport=self._transport, timeout=self._timeout)
        from ..tls import public_ssl_context

        return httpx.AsyncClient(verify=public_ssl_context(), timeout=self._timeout)

    async def synthesize(
        self,
        text: str,
        *,
        voice: str = "",
        speed: float = 1.0,
        response_format: str = "wav",
        instructions: str = "",
    ) -> bytes:
        body: dict[str, Any] = {
            "model": self._model,
            "input": text,
            "response_format": (response_format or "wav").strip().lower() or "wav",
        }
        # voice / speed 只在非默认时发送：OpenRouter 上的 Fish / Qwen / Seed 等接受无 voice 请求，
        # 部分网关对非默认 speed 直接 400；OpenAI 等要求 voice 的服务由用户在设置里填写。
        voice_clean = (voice or "").strip()
        if voice_clean:
            body["voice"] = voice_clean
        speed_clamped = max(0.25, min(4.0, float(speed or 1.0)))
        if abs(speed_clamped - 1.0) > 1e-6:
            body["speed"] = speed_clamped
        if (instructions or "").strip():
            body["instructions"] = instructions.strip()
        headers = {"Accept": "*/*"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        async with self._sem:
            try:
                async with self._client() as client:
                    resp = await client.post(self.speech_url, json=body, headers=headers)
            except httpx.TimeoutException as exc:
                raise TTSError("TTS_TIMEOUT", str(exc)[:200]) from exc
            except httpx.HTTPError as exc:
                raise TTSError("TTS_CONNECT_FAILED", str(exc)[:200]) from exc

        if resp.status_code >= 400:
            detail = resp.text[:300] if resp.content else f"HTTP {resp.status_code}"
            raise TTSError(_error_code_for_status(resp.status_code), detail)
        content_type = (resp.headers.get("content-type") or "").lower()
        if "json" in content_type:
            # 某些网关对错误仍返回 200 + JSON
            raise TTSError("TTS_BAD_RESPONSE", resp.text[:300])
        if not resp.content or len(resp.content) < 64:
            raise TTSError("TTS_EMPTY_AUDIO", f"{len(resp.content or b'')} bytes")
        return resp.content
