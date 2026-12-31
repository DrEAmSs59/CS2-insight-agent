import asyncio
from pathlib import Path

import pytest

from app.commentary import pipeline
from app.commentary.pipeline import CommentaryOptions, prepare_commentary_clips
from app.commentary.tts_client import TTSError
from app.env_utils import AppConfig, TTSConfig
from app.montage_exceptions import MontageComposerError


class _FakeTTS:
    model = "fake-tts"

    def __init__(self, fail_code=None):
        self.calls = []
        self.fail_code = fail_code

    async def synthesize(self, text, *, voice="", speed=1.0, response_format="wav", instructions=""):
        self.calls.append({"text": text, "voice": voice, "speed": speed, "format": response_format})
        if self.fail_code:
            raise TTSError(self.fail_code, "boom")
        return b"RIFF" + text.encode("utf-8") + b"\x00" * 100


def _rows(tmp_path: Path) -> dict[int, dict]:
    clip_a = tmp_path / "a.mkv"
    clip_b = tmp_path / "b.mkv"
    clip_a.write_bytes(b"a")
    clip_b.write_bytes(b"b")
    return {
        1: {
            "id": 1, "output_path": str(clip_a), "duration_sec": 14.0, "category": "highlight",
            "player_name": "Kenny", "weapon_used": "ak47", "kill_count": 3, "round": 5,
            "kill_markers": [{"video_sec": 5.0}, {"video_sec": 9.0}],
        },
        2: {
            "id": 2, "output_path": str(clip_b), "duration_sec": 1.0, "category": "fail",
            "player_name": "Kenny", "kill_markers": [],
        },
    }


def _config(**tts) -> AppConfig:
    cfg = AppConfig()
    cfg.locale = "zh"
    cfg.tts = TTSConfig(base_url="http://127.0.0.1:8000/v1", voice="narrator", voice_en="caster", **tts)
    return cfg


@pytest.fixture
def patched(monkeypatch, tmp_path):
    """Replace ffprobe / ffmpeg work with deterministic fakes."""
    import app.video_composer as vc

    probes = {}

    def fake_probe(path, ffprobe):
        probes[str(path)] = True
        return {"duration": 14.0 if path.name.startswith("a") else 1.0, "has_audio": True, "width": 1920, "height": 1080, "fps": 60.0}

    monkeypatch.setattr(vc, "probe_video_audio_summary", fake_probe)
    monkeypatch.setattr(vc, "resolve_ffprobe_binary", lambda ffmpeg_bin: Path("ffprobe.exe"))
    monkeypatch.setattr(pipeline, "probe_media_duration", lambda path, ffprobe: 2.0)
    monkeypatch.setattr(pipeline, "commentary_cache_dir", lambda: tmp_path / "cache")

    mixed = []

    def fake_mix(**kwargs):
        mixed.append(kwargs)
        kwargs["out_path"].parent.mkdir(parents=True, exist_ok=True)
        kwargs["out_path"].write_bytes(b"voiced")
        return kwargs["out_path"]

    monkeypatch.setattr(pipeline, "mix_voice_into_clip", fake_mix)
    return {"mixed": mixed, "probes": probes}


def test_pipeline_voices_eligible_clips_and_skips_short_ones(tmp_path, patched):
    rows = _rows(tmp_path)
    tts = _FakeTTS()
    progress = []
    result = asyncio.run(
        prepare_commentary_clips(
            ffmpeg_bin=Path("ffmpeg.exe"),
            rows=rows,
            clip_ids=[1, 2, 1],
            options=CommentaryOptions(enabled=True, language="auto", volume=1.2),
            config=_config(),
            work_dir=tmp_path / "work",
            progress=lambda frac, stage: progress.append((frac, stage)),
            tts_client=tts,
            writer=None,
        )
    )
    assert result.language == "zh"
    assert set(result.clip_paths) == {1}
    assert result.skipped == [2]
    assert result.clip_paths[1].name == "commentary_1.mkv" and result.clip_paths[1].is_file()
    # 两句：开场 + 最后一杀后的反应，均用中文音色
    assert len(tts.calls) == 3
    assert all(c["voice"] == "narrator" for c in tts.calls)
    assert result.scripts[1].source == "template"
    mix = patched["mixed"][0]
    assert mix["clip_has_audio"] is True and mix["voice_volume"] == 1.2 and len(mix["cues"]) == 3
    assert mix["cues"][0].at_sec == 0.4 and mix["cues"][-1].at_sec > 9.0
    assert mix["tail_sec"] >= 0.0
    assert progress[-1] == (1.0, "commentary")
    # 缓存：同一文本只合成一次
    cached = list((tmp_path / "cache").glob("*.wav"))
    assert len(cached) == 3


def test_pipeline_uses_english_voice_for_english_language(tmp_path, patched):
    tts = _FakeTTS()
    result = asyncio.run(
        prepare_commentary_clips(
            ffmpeg_bin=Path("ffmpeg.exe"), rows=_rows(tmp_path), clip_ids=[1],
            options=CommentaryOptions(enabled=True, language="en"), config=_config(),
            work_dir=tmp_path / "work", tts_client=tts, writer=None,
        )
    )
    assert result.language == "en"
    assert all(c["voice"] == "caster" for c in tts.calls)
    assert "Kenny" in result.scripts[1].lines[0].text


def test_pipeline_reuses_cached_audio(tmp_path, patched):
    tts = _FakeTTS()
    kwargs = dict(
        ffmpeg_bin=Path("ffmpeg.exe"), rows=_rows(tmp_path), clip_ids=[1],
        options=CommentaryOptions(enabled=True, language="zh"), config=_config(),
        work_dir=tmp_path / "work", tts_client=tts, writer=None,
    )
    asyncio.run(prepare_commentary_clips(**kwargs))
    asyncio.run(prepare_commentary_clips(**kwargs))
    assert len(tts.calls) == 3  # second run hits the cache


def test_pipeline_fails_loudly_when_tts_errors(tmp_path, patched):
    with pytest.raises(MontageComposerError) as exc:
        asyncio.run(
            prepare_commentary_clips(
                ffmpeg_bin=Path("ffmpeg.exe"), rows=_rows(tmp_path), clip_ids=[1],
                options=CommentaryOptions(enabled=True), config=_config(),
                work_dir=tmp_path / "work", tts_client=_FakeTTS(fail_code="TTS_AUTH_FAILED"), writer=None,
            )
        )
    assert exc.value.code == "MONTAGE_COMMENTARY_TTS_FAILED"
    assert exc.value.params["reason"] == "TTS_AUTH_FAILED"


def test_pipeline_requires_configured_tts(tmp_path, patched):
    cfg = AppConfig()
    with pytest.raises(MontageComposerError) as exc:
        asyncio.run(
            prepare_commentary_clips(
                ffmpeg_bin=Path("ffmpeg.exe"), rows=_rows(tmp_path), clip_ids=[1],
                options=CommentaryOptions(enabled=True), config=cfg, work_dir=tmp_path / "work",
            )
        )
    assert exc.value.code == "MONTAGE_COMMENTARY_TTS_NOT_CONFIGURED"


def test_pipeline_missing_clip_file(tmp_path, patched):
    rows = _rows(tmp_path)
    Path(rows[1]["output_path"]).unlink()
    with pytest.raises(MontageComposerError) as exc:
        asyncio.run(
            prepare_commentary_clips(
                ffmpeg_bin=Path("ffmpeg.exe"), rows=rows, clip_ids=[1],
                options=CommentaryOptions(enabled=True), config=_config(),
                work_dir=tmp_path / "work", tts_client=_FakeTTS(), writer=None,
            )
        )
    assert exc.value.code == "MONTAGE_CLIP_FILE_MISSING"


def test_options_from_mapping_sanitizes():
    opts = CommentaryOptions.from_mapping({"enabled": 1, "language": "FR", "volume": "9", "style": "x", "voice": " v "})
    assert opts.enabled is True and opts.language == "auto" and opts.volume == 2.0
    assert opts.style == "hype" and opts.voice == "v" and opts.duck is True
    assert CommentaryOptions.from_mapping(None).enabled is False
    assert CommentaryOptions.from_mapping({"language": "en", "duck": False}).to_mapping()["duck"] is False


def test_build_script_writer_requires_ai_mode_and_key():
    cfg = AppConfig()
    assert pipeline.build_script_writer(cfg, CommentaryOptions()) is None
    cfg.ai_mode = True
    assert pipeline.build_script_writer(cfg, CommentaryOptions()) is None
    cfg.llm.api_key = "****abcd"
    assert pipeline.build_script_writer(cfg, CommentaryOptions()) is None
    cfg.llm.api_key = "sk-real"
    cfg.llm.base_url = "https://api.example.test/v1"
    writer = pipeline.build_script_writer(cfg, CommentaryOptions(style="analyst"))
    assert writer is not None and writer._style == "analyst"
    cfg.llm.api_key = ""
    cfg.llm.base_url = "http://127.0.0.1:11434/v1"
    assert pipeline.build_script_writer(cfg, CommentaryOptions()) is not None
