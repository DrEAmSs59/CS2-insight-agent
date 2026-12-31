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


def test_filter_with_tail_clones_last_frame_and_pads_audio():
    fc = build_voice_mix_filter(clip_has_audio=True, clip_duration_sec=6.6, cues=[_cue(at=6.3, dur=2.0, window=3.0)], tail_sec=2.5)
    assert "[0:v:0]tpad=stop_mode=clone:stop_duration=2.500[vout]" in fc
    assert "apad=pad_dur=2.500[game]" in fc
    fc2 = build_voice_mix_filter(clip_has_audio=False, clip_duration_sec=6.6, cues=[_cue()], tail_sec=1.0, duck=False)
    assert "atrim=0:7.600" in fc2


def test_command_with_tail_reencodes_video(tmp_path):
    from app.commentary.mixer import tail_video_codec

    cmd = build_voice_mix_command(
        ffmpeg_bin=Path("ffmpeg.exe"), clip_path=tmp_path / "c.mp4", cues=[_cue()], out_path=tmp_path / "o.mp4",
        clip_has_audio=True, clip_duration_sec=6.6, tail_sec=2.0, video_args=["-c:v", "h264_nvenc", "-preset", "p4"],
    )
    assert "-map" in cmd and "[vout]" in cmd and "copy" not in cmd
    assert cmd[cmd.index("-c:v") + 1] == "h264_nvenc"
    plain = build_voice_mix_command(
        ffmpeg_bin=Path("ffmpeg.exe"), clip_path=tmp_path / "c.mp4", cues=[_cue()], out_path=tmp_path / "o.mp4",
        clip_has_audio=True, clip_duration_sec=6.6,
    )
    assert plain[plain.index("-c:v") + 1] == "copy" and "0:v:0" in plain
    assert tail_video_codec(Path("definitely-missing-ffmpeg.exe")) == "libx264"
