"""把解说人声按落点混进单个片段：视频流直接拷贝，只重编音频。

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
) -> str:
    if not cues:
        raise ValueError("build_voice_mix_filter: cues must not be empty")
    parts: list[str] = []
    if clip_has_audio:
        parts.append(f"[0:a]{AUDIO_STD}[game]")
    else:
        parts.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{_fmt(clip_duration_sec)},asetpts=N/SR/TB[game]")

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
) -> list[str]:
    fc = build_voice_mix_filter(
        clip_has_audio=clip_has_audio,
        clip_duration_sec=clip_duration_sec,
        cues=cues,
        voice_volume=voice_volume,
        duck=duck,
    )
    cmd = [str(ffmpeg_bin), "-y", "-hide_banner", "-loglevel", "error", "-i", str(clip_path)]
    for cue in cues:
        cmd += ["-i", str(cue.path)]
    cmd += [
        "-filter_complex", fc,
        "-map", "0:v:0",
        "-map", "[aout]",
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", "192k",
        "-shortest",
        str(out_path),
    ]
    return cmd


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
) -> Path:
    from ..video_composer import _run_ffmpeg_capture

    cmd = build_voice_mix_command(
        ffmpeg_bin=ffmpeg_bin,
        clip_path=clip_path,
        cues=cues,
        out_path=out_path,
        clip_has_audio=clip_has_audio,
        clip_duration_sec=clip_duration_sec,
        voice_volume=voice_volume,
        duck=duck,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    result = _run_ffmpeg_capture(cmd, timeout=1800, stage="montage_commentary_mix", output_path=out_path)
    if result.returncode != 0 or not out_path.is_file():
        logger.error(
            "commentary mix failed name=%s returncode=%s stderr=%s",
            clip_path.name,
            getattr(result, "returncode", "?"),
            (getattr(result, "stderr", "") or "")[-800:],
        )
        raise MontageComposerError("MONTAGE_COMMENTARY_MIX_FAILED", name=clip_path.name)
    return out_path
