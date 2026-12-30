import asyncio
import json
from types import SimpleNamespace

from app.commentary.script import (
    ClipFacts,
    CommentaryScriptWriter,
    build_script,
    build_user_message,
    chars_budget,
    facts_from_row,
    fit_text,
    parse_lines_json,
    plan_slots,
    resolve_commentary_language,
    select_system_prompt,
    template_lines,
    weapon_display_name,
)


def _facts(**overrides) -> ClipFacts:
    base = dict(
        clip_id=7,
        duration_sec=14.0,
        category="highlight",
        map_name="de_mirage",
        round=12,
        player="Kenny",
        weapon="ak47",
        kill_count=3,
        victims=["a", "b", "c"],
        tags=["三杀", "颗秒"],
        kill_markers=[
            {"video_sec": 5.2, "victim": "a", "weapon": "ak47", "headshot": True},
            {"video_sec": 7.0, "victim": "b", "weapon": "ak47"},
            {"video_sec": 9.1, "victim": "c", "weapon": "ak47"},
        ],
    )
    base.update(overrides)
    return ClipFacts(**base)


# ─── 落点规划 ─────────────────────────────────────────────────────────────────

def test_plan_slots_intro_before_first_kill_and_payoff_after_last():
    slots = plan_slots(_facts())
    kinds = [s.kind for s in slots]
    assert kinds == ["intro", "payoff"]
    intro, payoff = slots
    assert intro.at_sec == 0.6
    # 开场必须在第一杀（5.2s）前说完
    assert intro.at_sec + intro.window_sec <= 5.2
    # 反应句落在最后一杀之后，且不超出片段末尾
    assert payoff.at_sec > 9.1
    assert payoff.at_sec + payoff.window_sec <= 14.0


def test_plan_slots_without_markers_gives_single_intro():
    slots = plan_slots(_facts(kill_markers=[], duration_sec=8.0))
    assert [s.kind for s in slots] == ["intro"]
    assert slots[0].at_sec + slots[0].window_sec <= 8.0


def test_plan_slots_moves_payoff_onto_last_kill_when_tail_is_short():
    # 录制器在最后一杀后只留 ~1s：反应句提前到最后一杀落地前开始，短窗口压着枪声喊
    slots = plan_slots(_facts(duration_sec=10.0))  # last kill 9.1s
    assert [s.kind for s in slots] == ["intro", "payoff"]
    intro, payoff = slots
    assert payoff.at_sec < 9.1
    assert payoff.at_sec >= 9.1 - 0.4 - 1e-6
    assert payoff.window_sec >= 1.0
    assert payoff.at_sec + payoff.window_sec <= 10.0
    assert intro.at_sec + intro.window_sec <= payoff.at_sec


def test_plan_slots_drops_payoff_when_clip_ends_on_the_kill():
    slots = plan_slots(_facts(kill_markers=[{"video_sec": 2.0}, {"video_sec": 9.9}], duration_sec=10.0))
    assert [s.kind for s in slots] == ["intro"]


def test_plan_slots_too_short_clip_has_no_slots():
    assert plan_slots(_facts(duration_sec=1.5, kill_markers=[])) == []


def test_plan_slots_squeezes_intro_when_first_kill_is_immediate():
    slots = plan_slots(_facts(kill_markers=[{"video_sec": 1.0}, {"video_sec": 6.0}], duration_sec=14.0))
    intro = slots[0]
    assert intro.kind == "intro"
    assert intro.window_sec >= 1.5


# ─── 预算与裁剪 ───────────────────────────────────────────────────────────────

def test_budget_scales_with_window_and_language():
    assert chars_budget(4.0, "zh") == int(4.0 * 4.2 * 0.9)
    assert chars_budget(4.0, "en") > chars_budget(4.0, "zh")


def test_fit_text_cuts_at_punctuation_for_zh():
    text = "第十二回合，Kenny的AK开始发力了，这波对枪非常自信，连续三个点位压制。"
    out = fit_text(text, 20, "zh")
    assert len(out) <= 20
    assert out.endswith(("，", "。", "！"))


def test_fit_text_cuts_at_word_boundary_for_en():
    text = "Round twelve and Kenny is swinging the AK with total confidence across three angles"
    out = fit_text(text, 40, "en")
    assert len(out) <= 41
    assert not out.endswith(" ")


def test_fit_text_keeps_short_text():
    assert fit_text("  双杀  到手 ", 50, "zh") == "双杀 到手"


# ─── 语言 / 武器 ─────────────────────────────────────────────────────────────

def test_resolve_language_explicit_and_auto(monkeypatch):
    assert resolve_commentary_language("en", "zh") == "en"
    assert resolve_commentary_language("zh", "en") == "zh"
    assert resolve_commentary_language("auto", "en") == "en"
    assert resolve_commentary_language("auto", "zh") == "zh"
    assert resolve_commentary_language("fr", "zh") == "zh"


def test_weapon_display_names():
    assert weapon_display_name("weapon_ak47", "zh") == "AK-47"
    assert weapon_display_name("deagle", "zh") == "沙鹰"
    assert weapon_display_name("deagle", "en") == "Deagle"
    assert weapon_display_name("knife_karambit", "en") == "knife"
    assert weapon_display_name("", "zh") == ""


# ─── 模板兜底 ─────────────────────────────────────────────────────────────────

def test_template_lines_respect_budget_and_mention_player():
    facts = _facts()
    slots = plan_slots(facts)
    zh = template_lines(facts, slots, "zh")
    en = template_lines(facts, slots, "en")
    assert len(zh) == len(slots) == len(en)
    assert "Kenny" in zh[0] and "Kenny" in en[0]
    assert "三杀" in zh[1]
    assert "Triple" in en[1]
    for line, slot in zip(zh, slots):
        assert len(line) <= chars_budget(slot.window_sec, "zh")


def test_template_lines_fail_category_names_killer():
    facts = _facts(category="fail", kill_count=0, killer_name="s1mple", kill_markers=[{"video_sec": 6.0}])
    slots = plan_slots(facts)
    zh = template_lines(facts, slots, "zh")
    assert any("s1mple" in line for line in zh)


# ─── LLM 路径 ─────────────────────────────────────────────────────────────────

def test_parse_lines_json_accepts_fenced_and_wrapped_output():
    assert parse_lines_json('```json\n{"lines": ["a", "b"]}\n```') == ["a", "b"]
    assert parse_lines_json('前缀 {"lines": ["x"]} 后缀') == ["x"]
    assert parse_lines_json('["p", "q"]') == ["p", "q"]
    assert parse_lines_json("not json") is None
    assert parse_lines_json('{"lines": []}') is None


def test_user_message_contains_limits_and_timeline():
    facts = _facts()
    slots = plan_slots(facts)
    zh = build_user_message(facts, slots, "zh")
    en = build_user_message(facts, slots, "en")
    assert "击杀轴" in zh and "5.2秒" in zh and "爆头" in zh
    assert "Kill timeline" in en and "headshot" in en
    assert "第1句" in zh and "line 1" in en
    assert "激情" in select_system_prompt("zh", "hype")
    assert "学习材料" in select_system_prompt("zh", "hype")
    assert "LESSON" in select_system_prompt("en", "hype")
    assert "LESSON" not in select_system_prompt("en", "analyst")
    assert "analyst" in select_system_prompt("en", "analyst")
    assert "JSON" in select_system_prompt("en", "unknown-style")


class _FakeCompletions:
    def __init__(self, content, calls):
        self.content = content
        self.calls = calls

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))])


def _writer(content, calls):
    writer = CommentaryScriptWriter(api_key="k", base_url="https://example.test/v1", model_name="gpt-4o-mini")
    writer._client = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions(content, calls)))
    return writer


def test_build_script_uses_llm_lines_and_trims_to_budget():
    calls = []
    long_line = "第十二回合，Kenny拿着AK从中路开始压制，这波对枪他非常自信，节奏完全在自己手里，队友只需要跟上就行了。"
    writer = _writer(json.dumps({"lines": [long_line, "三杀！太稳了！"]}, ensure_ascii=False), calls)
    facts = _facts()
    script = asyncio.run(build_script(facts, "zh", writer))
    assert script.source == "llm"
    assert len(script.lines) == 2
    assert len(script.lines[0].text) <= chars_budget(script.lines[0].window_sec, "zh")
    assert script.lines[1].text == "三杀！太稳了！"
    assert len(calls) == 1
    assert calls[0]["messages"][0]["role"] == "system"


def test_build_script_falls_back_to_template_on_bad_llm_output():
    calls = []
    writer = _writer("sorry, cannot help", calls)
    script = asyncio.run(build_script(_facts(), "en", writer))
    assert script.source == "template"
    assert script.lines and "Kenny" in script.lines[0].text


def test_build_script_without_writer_uses_template():
    script = asyncio.run(build_script(_facts(), "zh", None))
    assert script.source == "template"
    assert [l.kind for l in script.lines] == ["intro", "payoff"]


def test_facts_from_row_reads_flattened_clip_meta():
    row = {
        "id": 11,
        "duration_sec": "12.5",
        "category": "fail",
        "player_name": "Kenny",
        "weapon_used": "awp",
        "kill_count": None,
        "victims": "not-a-list",
        "context_tags": ["电击枪"],
        "kill_markers": [{"video_sec": 3.0}, "junk"],
        "killer_name": "ZywOo",
        "round": "7",
        "ai_commentary": "这波下饭",
    }
    facts = facts_from_row(row)
    assert facts.clip_id == 11 and facts.duration_sec == 12.5
    assert facts.player == "Kenny" and facts.round == 7 and facts.kill_count == 0
    assert facts.victims == [] and facts.tags == ["电击枪"]
    assert facts.kill_markers == [{"video_sec": 3.0}]
    assert facts.killer_name == "ZywOo" and facts.existing_comment == "这波下饭"
