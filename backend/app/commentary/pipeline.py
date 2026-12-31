"""合辑导出前的解说配音串联：逐片段 规划 → 写词 → 合成 → 混音，产出带解说的临时副本。"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from ..env_utils import AppConfig, get_data_dir, llm_api_key_configured
from ..montage_exceptions import MontageComposerError
from .style_pack import load_style_pack
from .mixer import VoiceCue, cue_effective_duration, mix_voice_into_clip, probe_media_duration
from .script import (
    ClipFacts,
    CommentaryScript,
    CommentaryScriptWriter,
    build_script,
    facts_from_row,
    resolve_commentary_language,
)
from .situation import load_match_results
from .style_pack import append_approved_sample, build_sample
from .tts_client import TTSClient, TTSError, tts_cache_key, tts_is_configured

logger = logging.getLogger(__name__)

COMMENTARY_LANGUAGES = ("auto", "zh", "en")
COMMENTARY_STYLES = ("hype", "analyst")
DEFAULT_FREEZE_TAIL_SEC = 3.0
MAX_FREEZE_TAIL_SEC = 4.0
TAIL_VOICE_MARGIN_SEC = 0.3


@dataclass
class CommentaryOptions:
    enabled: bool = False
    language: str = "auto"   # auto | zh | en
    volume: float = 1.0      # 0 ~ 2
    voice: str = ""          # 覆盖设置中的音色；留空按语言取设置
    style: str = "hype"      # hype | analyst
    duck: bool = True
    # 收口句说不完时，允许把片段最后一帧定格延长最多这么多秒（0 = 不延长）
    freeze_tail_sec: float = DEFAULT_FREEZE_TAIL_SEC
    # 预览面板里用户确认/改过的解说词：clip_id -> 按槽位顺序的文本（空串 = 这句不说）
    lines: dict[int, list[str]] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, raw: Optional[dict[str, Any]]) -> "CommentaryOptions":
        raw = raw or {}
        lang = str(raw.get("language") or "auto").strip().lower()
        style = str(raw.get("style") or "hype").strip().lower()
        try:
            vol = max(0.0, min(2.0, float(raw.get("volume", 1.0))))
        except (TypeError, ValueError):
            vol = 1.0
        try:
            tail = max(0.0, min(MAX_FREEZE_TAIL_SEC, float(raw.get("freeze_tail_sec", DEFAULT_FREEZE_TAIL_SEC))))
        except (TypeError, ValueError):
            tail = DEFAULT_FREEZE_TAIL_SEC
        lines: dict[int, list[str]] = {}
        raw_lines = raw.get("lines")
        if isinstance(raw_lines, dict):
            for k, v in raw_lines.items():
                try:
                    cid = int(k)
                except (TypeError, ValueError):
                    continue
                if isinstance(v, list):
                    lines[cid] = [str(x or "").strip()[:300] for x in v][:4]
        return cls(
            enabled=bool(raw.get("enabled")),
            language=lang if lang in COMMENTARY_LANGUAGES else "auto",
            volume=vol,
            voice=str(raw.get("voice") or "").strip(),
            style=style if style in COMMENTARY_STYLES else "hype",
            duck=bool(raw.get("duck", True)),
            freeze_tail_sec=tail,
            lines=lines,
        )

    def to_mapping(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "language": self.language,
            "volume": self.volume,
            "voice": self.voice,
            "style": self.style,
            "duck": self.duck,
            "freeze_tail_sec": self.freeze_tail_sec,
            "lines": {str(k): list(v) for k, v in self.lines.items()},
        }


@dataclass
class CommentaryResult:
    language: str
    clip_paths: dict[int, Path] = field(default_factory=dict)
    scripts: dict[int, CommentaryScript] = field(default_factory=dict)
    skipped: list[int] = field(default_factory=list)
    archived: list[int] = field(default_factory=list)  # 已追加到风格包 samples 的片段
    tails: dict[int, float] = field(default_factory=dict)  # clip_id -> 实际用掉的定格延长秒数


def commentary_cache_dir() -> Path:
    return get_data_dir() / "commentary_cache"


def pick_voice(cfg: AppConfig, options: CommentaryOptions, language: str) -> str:
    if options.voice:
        return options.voice
    tts = cfg.tts
    if language == "en" and (tts.voice_en or "").strip():
        return tts.voice_en.strip()
    return (tts.voice or "").strip()


def build_script_writer(cfg: AppConfig, options: CommentaryOptions) -> Optional[CommentaryScriptWriter]:
    """AI 模式开启且 LLM 可用时用大模型写词，否则返回 None（走模板）。"""
    if not cfg.ai_mode:
        return None
    llm = cfg.llm
    key = (llm.api_key or "").strip()
    from ..env_utils import llm_base_url_is_local_host

    if not llm_api_key_configured(key) and not llm_base_url_is_local_host(llm.base_url):
        return None
    if key.startswith("****"):
        return None
    pack = load_style_pack(getattr(cfg.tts, "style_pack_dir", ""))
    reference_parts = [p for p in ((pack.reference_text if pack else ""), (cfg.tts.style_reference_text or "")) if p.strip()]
    try:
        return CommentaryScriptWriter.from_llm_config(
            llm,
            style=options.style,
            reference_text="\n\n".join(reference_parts),
            lessons=(pack.lessons if pack else None),
            system_prompts=(pack.system_prompts if pack else None),
        )
    except ValueError as exc:
        logger.warning("commentary: LLM writer unavailable, falling back to templates: %s", exc)
        return None


async def synthesize_cached(
    client: TTSClient,
    *,
    text: str,
    voice: str,
    speed: float,
    response_format: str,
    instructions: str,
    cache_dir: Path,
) -> Path:
    key = tts_cache_key(
        text=text, model=client.model, voice=voice, speed=speed,
        response_format=response_format, instructions=instructions,
    )
    target = cache_dir / f"{key}.{response_format}"
    if target.is_file() and target.stat().st_size > 64:
        return target
    audio = await client.synthesize(
        text, voice=voice, speed=speed, response_format=response_format, instructions=instructions,
    )
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".part")
    tmp.write_bytes(audio)
    tmp.replace(target)
    return target


async def prepare_commentary_clips(
    *,
    ffmpeg_bin: Path,
    rows: dict[int, dict[str, Any]],
    clip_ids: list[int],
    options: CommentaryOptions,
    config: AppConfig,
    work_dir: Path,
    progress: Optional[Callable[[float, str], None]] = None,
    cancel_event: Any = None,
    tts_client: Optional[TTSClient] = None,
    writer: Optional[CommentaryScriptWriter] = None,
    match_results: Optional[dict[str, dict[str, Any]]] = None,
) -> CommentaryResult:
    """为 ``clip_ids`` 中每个片段生成带解说音轨的副本（写入 ``work_dir``）。

    任一片段的 TTS 失败会抛出 ``MontageComposerError``：用户明确开启了解说，
    静默丢掉解说比导出失败更难察觉。没有可用落点（片段太短）的片段会原样保留。
    """
    from ..video_composer import probe_video_audio_summary, resolve_ffprobe_binary

    if not tts_is_configured(config.tts):
        raise MontageComposerError("MONTAGE_COMMENTARY_TTS_NOT_CONFIGURED")
    language = resolve_commentary_language(options.language, config.locale)
    client = tts_client or TTSClient.from_config(config.tts)
    script_writer = writer if writer is not None else build_script_writer(config, options)
    ffprobe = resolve_ffprobe_binary(ffmpeg_bin)
    cache_dir = commentary_cache_dir()
    work_dir.mkdir(parents=True, exist_ok=True)

    voice = pick_voice(config, options, language)
    speed = float(config.tts.speed or 1.0)
    response_format = config.tts.response_format or "wav"
    instructions = config.tts.instructions or ""

    result = CommentaryResult(language=language)
    unique_ids = list(dict.fromkeys(int(x) for x in clip_ids))
    if match_results is None:
        match_results = await load_match_results([rows.get(cid) for cid in unique_ids])
    total = max(1, len(unique_ids))

    for index, clip_id in enumerate(unique_ids):
        if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
            raise MontageComposerError("MONTAGE_EXPORT_CANCELLED")
        row = rows.get(clip_id)
        if not row:
            result.skipped.append(clip_id)
            continue
        clip_path = Path(str(row.get("output_path") or ""))
        if not clip_path.is_file():
            raise MontageComposerError("MONTAGE_CLIP_FILE_MISSING", name=clip_path.name or str(clip_id))

        info = await asyncio.to_thread(probe_video_audio_summary, clip_path, ffprobe)
        duration = float(info.get("duration") or 0.0)
        if duration <= 0:
            try:
                duration = float(row.get("duration_sec") or 0.0)
            except (TypeError, ValueError):
                duration = 0.0
        facts: ClipFacts = facts_from_row(
            row, duration_sec=duration, match_result=match_results.get(str(row.get("demo_path") or "").strip()),
        )
        script = await build_script(
            facts, language, script_writer,
            override_texts=options.lines.get(clip_id), tail_max_sec=options.freeze_tail_sec,
        )
        result.scripts[clip_id] = script
        if script.lines and clip_id in options.lines and getattr(config.tts, "style_pack_dir", ""):
            # 用户在预览面板里看过/改过这段的词并导出了：归档为一条审过的样本
            sample = build_sample(facts=facts, lines=script.lines, language=language, style=options.style, source="approved")
            if append_approved_sample(config.tts.style_pack_dir, sample):
                result.archived.append(clip_id)
        if not script.lines:
            result.skipped.append(clip_id)
            if progress:
                progress((index + 1) / total, "commentary")
            continue

        try:
            voice_paths = await asyncio.gather(*[
                synthesize_cached(
                    client,
                    text=line.text,
                    voice=voice,
                    speed=speed,
                    response_format=response_format,
                    instructions=instructions,
                    cache_dir=cache_dir,
                )
                for line in script.lines
            ])
        except TTSError as exc:
            logger.error("commentary TTS failed clip=%s code=%s detail=%s", clip_id, exc.code, exc.detail)
            raise MontageComposerError("MONTAGE_COMMENTARY_TTS_FAILED", reason=exc.code) from exc

        cues: list[VoiceCue] = []
        for line, vpath in zip(script.lines, voice_paths):
            vdur = await asyncio.to_thread(probe_media_duration, vpath, ffprobe)
            if vdur is None or vdur <= 0:
                raise MontageComposerError("MONTAGE_COMMENTARY_TTS_FAILED", reason="TTS_EMPTY_AUDIO")
            cues.append(VoiceCue(path=vpath, at_sec=line.at_sec, duration_sec=vdur, window_sec=line.window_sec))

        # 定格尾巴只延长到「最后一句真的说完」为止，不白白多冻画面
        tail_sec = 0.0
        if script.tail_sec > 0:
            voice_end = max(c.at_sec + cue_effective_duration(c) for c in cues)
            tail_sec = round(max(0.0, min(script.tail_sec, voice_end + TAIL_VOICE_MARGIN_SEC - duration)), 3)
        result.tails[clip_id] = tail_sec

        out_path = work_dir / f"commentary_{clip_id}{clip_path.suffix or '.mp4'}"
        await asyncio.to_thread(
            mix_voice_into_clip,
            ffmpeg_bin=ffmpeg_bin,
            clip_path=clip_path,
            cues=cues,
            out_path=out_path,
            clip_has_audio=bool(info.get("has_audio")),
            clip_duration_sec=duration,
            tail_sec=tail_sec,
            encoder_mode=str(getattr(config, "montage_encoder", "auto") or "auto"),
            voice_volume=options.volume,
            duck=options.duck,
        )
        result.clip_paths[clip_id] = out_path
        logger.info(
            "commentary clip=%s lang=%s source=%s lines=%s",
            clip_id, language, script.source, [f"{l.at_sec:.1f}s {l.text}" for l in script.lines],
        )
        if progress:
            progress((index + 1) / total, "commentary")
    return result
