"""把解说人声按落点混进单个片段：视频流直接拷贝，只重编音频。
需要「定格延长尾巴」时例外：最后一帧用 tpad 克隆延长 tail_sec 秒，视频重编一次（优先硬件编码器）。

在合辑拼接之前逐片段处理，这样转场、片头片尾、BGM 混音都无需改动。
游戏原声在解说出现的时间窗内做闪避（volume 表达式，与 LiteCut 的 BGM 闪避同思路）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from ..montage_exceptions import MontageComposerError

logger = logging.getLogger(__name__)

AUDIO_STD = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
DUCK_LEAD_SEC = 0.15
DUCK_TAIL_SEC = 0.25
MAX_ATEMPO = 1.35  # 超窗时最多提速 35%，再长就只能截断在片段末尾

# 定格尾巴需要重编视频：按编码器给一套「质量优先、够快」的参数（探测用的那套画质太低）
_TAIL_ENCODE_ARGS: dict[str, list[str]] = {
    "h264_nvenc": ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "19", "-b:v", "0", "-pix_fmt", "yuv420p"],
    "h264_qsv": ["-c:v", "h264_qsv", "-preset", "medium", "-global_quality", "20", "-pix_fmt", "yuv420p"],
    "h264_amf": ["-c:v", "h264_amf", "-usage", "transcoding", "-quality", "balanced", "-rc", "cqp", "-qp_i", "18", "-qp_p", "20", "-pix_fmt", "yuv420p"],
    "libx264": ["-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p"],
}


@dataclass
class VoiceCue:
    path: Path
    at_sec: float
    duration_sec: float
    window_sec: float


def _fmt(v: float) -> str:
    return f"{max(0.0, float(v)):.3f}"


def cue_tempo(cue: VoiceCue) -> float:
    """人声比落点窗口长时的提速倍率（1.0 表示不动）。"""
    if cue.duration_sec <= 0 or cue.window_sec <= 0:
        return 1.0
    ratio = cue.duration_sec / cue.window_sec
    if ratio <= 1.02:
        return 1.0
    return min(MAX_ATEMPO, round(ratio, 3))


def cue_effective_duration(cue: VoiceCue) -> float:
    return cue.duration_sec / cue_tempo(cue)


def build_voice_mix_filter(
    *,
    clip_has_audio: bool,
    clip_duration_sec: float,
    cues: list[VoiceCue],
    voice_volume: float = 1.0,
    duck: bool = True,
    duck_level: float = 0.35,
    tail_sec: float = 0.0,
) -> str:
    if not cues:
        raise ValueError("build_voice_mix_filter: cues must not be empty")
    tail = max(0.0, float(tail_sec or 0.0))
    parts: list[str] = []
    if tail > 0:
        # 最后一帧克隆延长；音频同步补静音，amix 取 first（游戏声）的长度 = 片长 + 尾巴
        parts.append(f"[0:v:0]tpad=stop_mode=clone:stop_duration={_fmt(tail)}[vout]")
    if clip_has_audio:
        pad = f",apad=pad_dur={_fmt(tail)}" if tail > 0 else ""
        parts.append(f"[0:a]{AUDIO_STD}{pad}[game]")
    else:
        parts.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{_fmt(clip_duration_sec + tail)},asetpts=N/SR/TB[game]")

    vol = max(0.0, min(2.0, float(voice_volume)))
    voice_labels: list[str] = []
    for i, cue in enumerate(cues):
        chain = [AUDIO_STD]
        tempo = cue_tempo(cue)
        if tempo > 1.0:
            chain.append(f"atempo={tempo:.3f}")
        if abs(vol - 1.0) > 1e-6:
            chain.append(f"volume={vol:.3f}")
        delay_ms = int(round(max(0.0, cue.at_sec) * 1000))
        chain.append(f"adelay={delay_ms}:all=1")
        label = f"[vc{i}]"
        parts.append(f"[{i + 1}:a]{','.join(chain)}{label}")
        voice_labels.append(label)

    if len(voice_labels) == 1:
        voice_label = voice_labels[0]
    else:
        parts.append(
            "".join(voice_labels)
            + f"amix=inputs={len(voice_labels)}:duration=longest:dropout_transition=0:normalize=0[voice]"
        )
        voice_label = "[voice]"

    game_label = "[game]"
    if duck:
        level = max(0.0, min(1.0, float(duck_level)))
        windows = []
        for cue in cues:
            start = max(0.0, cue.at_sec - DUCK_LEAD_SEC)
            end = cue.at_sec + cue_effective_duration(cue) + DUCK_TAIL_SEC
            windows.append(f"between(t\\,{_fmt(start)}\\,{_fmt(end)})")
        # 多个窗口用加法：任一 between 命中则和 > 0（ffmpeg 表达式没有可变参数的 or）
        cond = windows[0] if len(windows) == 1 else "gt(" + "+".join(windows) + "\\,0)"
        parts.append(f"[game]volume='if({cond}\\,{level:.3f}\\,1)':eval=frame[gamed]")
        game_label = "[gamed]"

    parts.append(f"{game_label}{voice_label}amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]")
    return ";".join(parts)


def build_voice_mix_command(
    *,
    ffmpeg_bin: Path,
    clip_path: Path,
    cues: list[VoiceCue],
    out_path: Path,
    clip_has_audio: bool,
    clip_duration_sec: float,
    voice_volume: float = 1.0,
    duck: bool = True,
    tail_sec: float = 0.0,
    video_args: Optional[list[str]] = None,
) -> list[str]:
    """``tail_sec`` > 0 时视频要重编（``video_args``，默认 libx264）；否则直接拷贝视频流。"""
    tail = max(0.0, float(tail_sec or 0.0))
    fc = build_voice_mix_filter(
        clip_has_audio=clip_has_audio,
        clip_duration_sec=clip_duration_sec,
        cues=cues,
        voice_volume=voice_volume,
        duck=duck,
        tail_sec=tail,
    )
    cmd = [str(ffmpeg_bin), "-y", "-hide_banner", "-loglevel", "error", "-i", str(clip_path)]
    for cue in cues:
        cmd += ["-i", str(cue.path)]
    cmd += ["-filter_complex", fc]
    if tail > 0:
        cmd += ["-map", "[vout]", "-map", "[aout]", *(video_args or _TAIL_ENCODE_ARGS["libx264"])]
    else:
        cmd += ["-map", "0:v:0", "-map", "[aout]", "-c:v", "copy"]
    cmd += [
        "-c:a", "aac",
        "-b:a", "192k",
        "-shortest",
        str(out_path),
    ]
    return cmd


def tail_video_codec(ffmpeg_bin: Path, encoder_mode: str = "auto") -> str:
    """定格尾巴重编视频用哪个 H.264 编码器：跟合辑导出的设置走（auto = NVENC→QSV→AMF→libx264）。"""
    try:
        from ..montage_encoder import resolve_h264_codec_name

        codec = resolve_h264_codec_name(ffmpeg_bin, encoder_mode or "auto")
    except Exception as exc:  # noqa: BLE001
        logger.warning("commentary tail: encoder resolve failed (%s), using libx264", exc)
        codec = "libx264"
    return codec if codec in _TAIL_ENCODE_ARGS else "libx264"


def probe_media_duration(path: Path, ffprobe: Path) -> Optional[float]:
    """任意音 / 视频文件的时长（秒）；探测失败返回 None。"""
    from ..video_composer import ffprobe_streams

    try:
        data = ffprobe_streams(path, ffprobe, probe_stage="commentary_probe", file_role="voice")
    except Exception as exc:  # noqa: BLE001
        logger.warning("commentary probe failed for %s: %s", path.name, exc)
        return None
    fmt = data.get("format") if isinstance(data, dict) else None
    candidates: list[Any] = []
    if isinstance(fmt, dict):
        candidates.append(fmt.get("duration"))
    for st in (data.get("streams") or []) if isinstance(data, dict) else []:
        if isinstance(st, dict):
            candidates.append(st.get("duration"))
    for c in candidates:
        try:
            v = float(c)
        except (TypeError, ValueError):
            continue
        if v > 0:
            return v
    return None


def mix_voice_into_clip(
    *,
    ffmpeg_bin: Path,
    clip_path: Path,
    cues: list[VoiceCue],
    out_path: Path,
    clip_has_audio: bool,
    clip_duration_sec: float,
    voice_volume: float = 1.0,
    duck: bool = True,
    tail_sec: float = 0.0,
    encoder_mode: str = "auto",
) -> Path:
    from ..video_composer import _run_ffmpeg_capture

    tail = max(0.0, float(tail_sec or 0.0))
    codec = tail_video_codec(ffmpeg_bin, encoder_mode) if tail > 0 else ""
    attempts = [codec] if tail > 0 else [""]
    if tail > 0 and codec != "libx264":
        attempts.append("libx264")  # 硬件编码器打开失败就退回软编
    out_path.parent.mkdir(parents=True, exist_ok=True)
    result = None
    for attempt in attempts:
        cmd = build_voice_mix_command(
            ffmpeg_bin=ffmpeg_bin,
            clip_path=clip_path,
            cues=cues,
            out_path=out_path,
            clip_has_audio=clip_has_audio,
            clip_duration_sec=clip_duration_sec,
            voice_volume=voice_volume,
            duck=duck,
            tail_sec=tail,
            video_args=_TAIL_ENCODE_ARGS.get(attempt) if attempt else None,
        )
        result = _run_ffmpeg_capture(cmd, timeout=1800, stage="montage_commentary_mix", output_path=out_path)
        if result.returncode == 0 and out_path.is_file():
            break
        if attempt and attempt != "libx264":
            logger.warning("commentary tail encode with %s failed, retrying with libx264: %s", attempt, (getattr(result, "stderr", "") or "")[-400:])
    if result is None or result.returncode != 0 or not out_path.is_file():
        logger.error(
            "commentary mix failed name=%s returncode=%s stderr=%s",
            clip_path.name,
            getattr(result, "returncode", "?"),
            (getattr(result, "stderr", "") or "")[-800:],
        )
        raise MontageComposerError("MONTAGE_COMMENTARY_MIX_FAILED", name=clip_path.name)
    return out_path
