from pathlib import Path

import pytest

from app.commentary.mixer import (
    VoiceCue,
    build_voice_mix_command,
    build_voice_mix_filter,
    cue_effective_duration,
    cue_tempo,
)


def _cue(at=0.6, dur=2.0, window=3.0, name="a.wav") -> VoiceCue:
    return VoiceCue(path=Path(name), at_sec=at, duration_sec=dur, window_sec=window)


def test_filter_single_cue_with_game_audio_and_ducking():
    fc = build_voice_mix_filter(clip_has_audio=True, clip_duration_sec=12.0, cues=[_cue()])
    parts = fc.split(";")
    assert parts[0].startswith("[0:a]aresample=48000")
    assert "[1:a]" in parts[1] and "adelay=600:all=1" in parts[1] and "[vc0]" in parts[1]
    # 闪避窗口：0.6-0.15 → 0.6+2.0+0.25
    assert "between(t\\,0.450\\,2.850)" in fc
    assert "volume='if(between" in fc and "eval=frame[gamed]" in fc
    assert fc.endswith("[gamed][vc0]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]")


def test_filter_without_clip_audio_uses_silence_source():
    fc = build_voice_mix_filter(clip_has_audio=False, clip_duration_sec=9.5, cues=[_cue()], duck=False)
    assert fc.startswith("anullsrc=r=48000:cl=stereo,atrim=0:9.500")
    assert "[game][vc0]amix" in fc
    assert "gamed" not in fc


def test_filter_multiple_cues_mixes_voice_and_sums_duck_windows():
    cues = [_cue(at=0.6, dur=1.5, window=3.0, name="a.wav"), _cue(at=8.0, dur=2.0, window=3.0, name="b.wav")]
    fc = build_voice_mix_filter(clip_has_audio=True, clip_duration_sec=12.0, cues=cues, voice_volume=1.4)
    assert "[2:a]" in fc and "adelay=8000:all=1" in fc
    assert "[vc0][vc1]amix=inputs=2:duration=longest" in fc
    assert "volume=1.400" in fc
    assert "gt(between(t\\,0.450\\,2.350)+between(t\\,7.850\\,10.250)\\,0)" in fc


def test_cue_tempo_speeds_up_overlong_voice_but_caps():
    assert cue_tempo(_cue(dur=2.0, window=3.0)) == 1.0
    assert cue_tempo(_cue(dur=3.6, window=3.0)) == 1.2
    assert cue_tempo(_cue(dur=9.0, window=3.0)) == 1.35
    assert cue_effective_duration(_cue(dur=3.6, window=3.0)) == pytest.approx(3.0)
    fc = build_voice_mix_filter(clip_has_audio=True, clip_duration_sec=12.0, cues=[_cue(dur=3.6, window=3.0)])
    assert "atempo=1.200" in fc


def test_command_copies_video_and_maps_mixed_audio(tmp_path):
    cues = [_cue(name="v1.wav"), _cue(at=5.0, name="v2.wav")]
    cmd = build_voice_mix_command(
        ffmpeg_bin=Path("ffmpeg.exe"),
        clip_path=tmp_path / "clip.mkv",
        cues=cues,
        out_path=tmp_path / "out.mkv",
        clip_has_audio=True,
        clip_duration_sec=10.0,
    )
    assert cmd[0] == "ffmpeg.exe"
    assert cmd.count("-i") == 3
    assert cmd[cmd.index("-map") + 1] == "0:v:0"
    assert "[aout]" in cmd
    assert cmd[cmd.index("-c:v") + 1] == "copy"
    assert cmd[cmd.index("-c:a") + 1] == "aac"
    assert cmd[-1] == str(tmp_path / "out.mkv")


def test_filter_requires_cues():
    with pytest.raises(ValueError):
        build_voice_mix_filter(clip_has_audio=True, clip_duration_sec=1.0, cues=[])
