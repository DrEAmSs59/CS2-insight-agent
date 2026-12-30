import asyncio
import json
from pathlib import Path

from app.commentary import pipeline, style_pack as sp
from app.commentary.pipeline import CommentaryOptions, build_script_writer, prepare_commentary_clips
from app.commentary.script import ClipFacts, CommentaryLine, select_system_prompt
from app.env_utils import AppConfig, LLMConfig, TTSConfig


def _pack(tmp_path: Path) -> Path:
    root = tmp_path / "pack"
    (root / "lessons").mkdir(parents=True)
    (root / "prompts").mkdir()
    (root / "references" / "youtube").mkdir(parents=True)
    (root / "lessons" / "caster-lesson.en.md").write_text("# L\n\n```\nMY CUSTOM LESSON: shout the name first.\n```\n", encoding="utf-8")
    (root / "prompts" / "system.zh.md").write_text("# S\n\n```\n你是解说。{style}\n只输出 JSON。\n```\n", encoding="utf-8")
    (root / "prompts" / "system.en.md").write_text("```\nno placeholder here\n```\n", encoding="utf-8")
    (root / "references" / "youtube" / "a.en.txt").write_text("ONE! TWO! he is on fire!\n", encoding="utf-8")
    (root / "references" / "b.txt").write_text("calm talk about economy\n", encoding="utf-8")
    return root


def test_load_pack_reads_lessons_prompts_and_references(tmp_path):
    root = _pack(tmp_path)
    pack = sp.load_style_pack(str(root))
    assert pack is not None and pack.active
    assert pack.lessons == {"en": "MY CUSTOM LESSON: shout the name first."}
    assert "zh" in pack.system_prompts and "en" not in pack.system_prompts  # en 缺 {style}，忽略
    assert pack.reference_files == ["references/b.txt", "references/youtube/a.en.txt"]
    assert "he is on fire" in pack.reference_text and "economy" in pack.reference_text
    assert sp.load_style_pack("") is None
    assert sp.load_style_pack(str(tmp_path / "nope")) is None


def test_pack_status_counts(tmp_path):
    root = _pack(tmp_path)
    (root / "samples").mkdir()
    (root / "samples" / "approved_lines.jsonl").write_text('{"a":1}\n\n{"b":2}\n', encoding="utf-8")
    st = sp.pack_status(str(root))
    assert st["exists"] and st["lessons"] == ["en"] and st["system_prompts"] == ["zh"]
    assert st["reference_files"] == 2 and st["samples"] == 2
    assert sp.pack_status("") == {"configured": False, "exists": False, "dir": ""}
    assert sp.pack_status(str(tmp_path / "missing"))["exists"] is False


def test_prompt_overrides_from_pack():
    p = select_system_prompt("en", "hype", "", lesson_override="MY CUSTOM LESSON")
    assert "MY CUSTOM LESSON" in p and "LESSON: how a Major" not in p
    p2 = select_system_prompt("zh", "analyst", "", system_override="你是解说。{style}")
    assert p2.startswith("你是解说。风格：冷静")
    p3 = select_system_prompt("zh", "hype", "", system_override="bad {missing}")
    assert "CS2 赛事解说员" in p3  # 坏模板回退内置


def test_writer_gets_pack_assets(tmp_path, monkeypatch):
    root = _pack(tmp_path)
    cfg = AppConfig()
    cfg.ai_mode = True
    cfg.llm = LLMConfig(model="m", api_key="sk-test-123456", base_url="https://llm.example.test/v1")
    cfg.tts = TTSConfig(base_url="https://tts.example.test/v1", api_key="k", style_reference_text="PASTED REF", style_pack_dir=str(root))
    captured = {}

    class FakeWriter:
        def __init__(self, **kw):
            captured.update(kw)

    monkeypatch.setattr(pipeline.CommentaryScriptWriter, "from_llm_config", classmethod(lambda cls, llm, **kw: FakeWriter(**kw)))
    build_script_writer(cfg, CommentaryOptions(enabled=True, style="hype"))
    assert captured["lessons"] == {"en": "MY CUSTOM LESSON: shout the name first."}
    assert "zh" in captured["system_prompts"]
    assert "he is on fire" in captured["reference_text"] and captured["reference_text"].endswith("PASTED REF")


def test_append_sample_and_build(tmp_path):
    root = _pack(tmp_path)
    facts = ClipFacts(clip_id=7, duration_sec=6.6, category="highlight", map_name="de_anubis", round=19, player="DJHB",
                      weapon="awp", kill_count=2, victims=["a", "b"], tags=["双杀"], kill_markers=[{"video_sec": 2.0}, {"video_sec": 5.5}])
    lines = [CommentaryLine("intro", "Round 19, DJHB!", 0.6, 1.2), CommentaryLine("payoff", "Double kill!", 5.1, 1.4)]
    sample = sp.build_sample(facts=facts, lines=lines, language="en", style="hype", source="approved")
    assert sample["facts"]["kill_markers"] == [2.0, 5.5] and sample["lines"] == ["Round 19, DJHB!", "Double kill!"]
    assert sample["slots"][1] == {"kind": "payoff", "at_sec": 5.1, "window_sec": 1.4}
    path = sp.append_approved_sample(str(root), sample)
    assert path == root / "samples" / "approved_lines.jsonl"
    rows = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines()]
    assert rows[0]["id"].endswith("/7") and rows[0]["source"] == "approved"
    assert sp.append_approved_sample("", sample) is None


def test_export_archives_reviewed_clips_only(tmp_path, monkeypatch):
    """导出时：只有带 lines（预览面板看过）的片段进 samples。"""
    root = _pack(tmp_path)
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    rows = {
        1: {"id": 1, "output_path": str(clip), "duration_sec": 6.6, "category": "highlight", "player_name": "DJHB",
            "kill_count": 2, "round": 19, "kill_markers": [{"video_sec": 2.0}, {"video_sec": 5.5}]},
        2: {"id": 2, "output_path": str(clip), "duration_sec": 6.6, "category": "highlight", "player_name": "DJHB",
            "kill_count": 1, "round": 3, "kill_markers": [{"video_sec": 2.0}]},
    }
    cfg = AppConfig()
    cfg.locale = "en"
    cfg.tts = TTSConfig(base_url="https://tts.example.test/v1", api_key="k", style_pack_dir=str(root))
    import app.video_composer as vc
    monkeypatch.setattr(vc, "probe_video_audio_summary", lambda path, ffprobe: {"duration": 6.6, "has_audio": True})
    monkeypatch.setattr(vc, "resolve_ffprobe_binary", lambda ffmpeg: Path("ffprobe"))

    class FakeTTS:
        model = "m"
        async def synthesize(self, text, **kw):
            return b"RIFF"

    async def fake_cached(client, **kw):
        p = tmp_path / "v.wav"
        p.write_bytes(b"RIFF")
        return p

    monkeypatch.setattr(pipeline, "synthesize_cached", fake_cached)
    monkeypatch.setattr(pipeline, "probe_media_duration", lambda *a, **k: 0.8)
    monkeypatch.setattr(pipeline, "mix_voice_into_clip", lambda *a, **k: None)
    opts = CommentaryOptions(enabled=True, language="en", lines={1: ["Round 19, DJHB!", "Double kill!"]})
    res = asyncio.run(prepare_commentary_clips(
        ffmpeg_bin=Path("ffmpeg"), rows=rows, clip_ids=[1, 2], options=opts, config=cfg,
        work_dir=tmp_path / "work", tts_client=FakeTTS(), writer=None,
    ))
    assert res.archived == [1]
    samples = (root / "samples" / "approved_lines.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(samples) == 1 and json.loads(samples[0])["lines"] == ["Round 19, DJHB!", "Double kill!"]
