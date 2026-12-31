import asyncio
import json
from types import SimpleNamespace

from app.commentary.situation import KillDetail, Situation
from app.commentary.script import (
    ClipFacts,
    CommentaryScriptWriter,
    build_script,
    build_user_message,
    chars_budget,
    facts_from_row,
    fit_limit,
    fit_text,
    parse_lines_json,
    plan_slots,
    planned_tail_sec,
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

def test_plan_slots_is_continuous_open_call_payoff():
    slots = plan_slots(_facts())  # kills 5.2 / 7.0 / 9.1, dur 14
    kinds = [s.kind for s in slots]
    assert kinds == ["open", "call", "call", "payoff"]
    open_, c1, c2, payoff = slots
    assert open_.at_sec == 0.4
    assert open_.at_sec + open_.window_sec <= 5.2 + 1.5 + 1e-6  # 允许压到第一杀后一点
    assert c1.kills_from == 1 and c1.kills_to == 1 and c1.next_kill == 2
    assert c1.at_sec >= 5.2 + 0.3 - 1e-6
    assert c2.kills_from == 2 and c2.kills_to == 2 and c2.next_kill == 3
    assert payoff.kills_from == 3 and payoff.kills_to == 3 and payoff.next_kill == 0
    assert payoff.at_sec >= 9.1 + 0.3 - 1e-6
    assert payoff.at_sec + payoff.window_sec <= 14.0 - 0.3 + 1e-6
    # 口播位不重叠
    for prev, nxt in zip(slots, slots[1:]):
        assert prev.at_sec + prev.window_sec <= nxt.at_sec + 1e-6


def test_plan_slots_without_markers_gives_single_open():
    slots = plan_slots(_facts(kill_markers=[], duration_sec=8.0))
    assert [s.kind for s in slots] == ["open"]
    assert slots[0].at_sec + slots[0].window_sec <= 8.0 - 0.3 + 1e-6


def test_plan_slots_freeze_tail_extends_payoff_past_clip_end():
    facts = _facts(duration_sec=10.0)  # last kill 9.1s：没有尾巴就说不了
    assert [s.kind for s in plan_slots(facts)] == ["open", "call", "call"]
    slots = plan_slots(facts, tail_max_sec=3.0)
    assert [s.kind for s in slots] == ["open", "call", "call", "payoff"]
    payoff = slots[-1]
    assert payoff.at_sec >= 9.1 + 0.3 - 1e-6
    assert payoff.at_sec + payoff.window_sec <= 13.0 - 0.3 + 1e-6
    assert payoff.window_sec >= 1.0
    assert 0 < planned_tail_sec(slots, 10.0) <= 3.0


def test_plan_slots_tail_is_capped():
    slots = plan_slots(_facts(duration_sec=10.0), tail_max_sec=99.0)
    assert planned_tail_sec(slots, 10.0) <= 4.0


def test_plan_slots_merges_tight_kills_into_next_call():
    slots = plan_slots(_facts(kill_markers=[{"video_sec": 2.0}, {"video_sec": 2.8}, {"video_sec": 7.0}], duration_sec=12.0))
    kinds = [s.kind for s in slots]
    assert kinds == ["open", "call", "payoff"]
    call = slots[1]
    assert (call.kills_from, call.kills_to) == (1, 2)  # 前两杀太近，一句话一起喊
    assert slots[2].kills_from == 3


def test_plan_slots_too_short_clip_has_no_slots():
    assert plan_slots(_facts(duration_sec=1.5, kill_markers=[])) == []


def test_plan_slots_open_leaves_room_for_first_call():
    slots = plan_slots(_facts(kill_markers=[{"video_sec": 1.0}, {"video_sec": 4.0}], duration_sec=14.0))
    assert [s.kind for s in slots] == ["open", "call", "payoff"]
    open_, call, _ = slots
    assert open_.window_sec >= 1.2
    assert call.window_sec >= 1.6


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
    assert "三杀" in zh[-1]
    assert "Three for Kenny" in en[-1]
    for line, slot in zip(zh, slots):
        assert len(line) <= chars_budget(slot.window_sec, "zh") + 3
    # 兜底模板也不许用口号
    for line in zh + en:
        for banned in ("注意看", "来了", "watch this", "here we go", "One!"):
            assert banned not in line


def test_template_lines_use_situation_facts():
    sit = Situation(side="CT", score_own=6, score_opp=12, economy_own="full", economy_opp="eco", round_won=False,
                    match_point_opp=True, target_weapon="AWP",
                    kills=[KillDetail(video_sec=5.2, victim="a", weapon="AWP", headshot=True, alive_own=3, alive_opp=5)])
    facts = _facts(situation=sit, kill_count=2, kill_markers=[{"video_sec": 5.2, "victim": "a"}, {"video_sec": 9.1, "victim": "b"}])
    slots = plan_slots(facts, tail_max_sec=3.0)
    en = template_lines(facts, slots, "en")
    zh = template_lines(facts, slots, "zh")
    assert "6-12" in en[0] and "match point" in en[0]
    assert "6比12" in zh[0] and "赛点" in zh[0]
    assert "headshot" in en[1] and "爆头" in zh[1]
    assert "round is lost" in en[-1] and "丢" in zh[-1]


def test_template_lines_fail_category_names_killer():
    facts = _facts(category="fail", kill_count=0, killer_name="s1mple", kill_markers=[{"video_sec": 6.0}])
    slots = plan_slots(facts, tail_max_sec=2.0)
    zh = template_lines(facts, slots, "zh")
    assert any("s1mple" in line for line in zh)


# ─── LLM 路径 ─────────────────────────────────────────────────────────────────

def test_parse_lines_json_accepts_fenced_and_wrapped_output():
    assert parse_lines_json('```json\n{"lines": ["a", "b"]}\n```') == ["a", "b"]
    assert parse_lines_json('前缀 {"lines": ["x"]} 后缀') == ["x"]
    assert parse_lines_json('["p", "q"]') == ["p", "q"]
    assert parse_lines_json("not json") is None
    assert parse_lines_json('{"lines": []}') is None


def test_user_message_contains_situation_limits_and_timeline():
    sit = Situation(side="CT", score_own=6, score_opp=12, economy_own="full", economy_opp="eco", round_won=False,
                    bomb_planted_clock="00:43", site="B",
                    kills=[KillDetail(video_sec=5.2, victim="a", weapon="AK-47", headshot=True, clock="00:23", seconds_left=92, alive_own=3, alive_opp=5)])
    facts = _facts(situation=sit)
    slots = plan_slots(facts, tail_max_sec=3.0)
    zh = build_user_message(facts, slots, "zh")
    en = build_user_message(facts, slots, "en")
    assert "局势数据" in zh and "6-12" in zh and "满配" in zh or "full" in zh
    assert "SITUATION SHEET" in en and "6-12" in en and "Bomb planted at 00:43" in en
    assert "第1段" in zh and "segment 1" in en
    assert "freezes on the last frame" in en and "定格" in zh
    assert "画面：" in zh and "On screen:" in en
    assert "击杀轴" in zh and "5.2秒" in zh
    assert "Kill timeline" in en and "headshot" in en


def test_system_prompt_teaches_structure_and_bans_slogans():
    zh = select_system_prompt("zh", "hype")
    en = select_system_prompt("en", "hype")
    assert "解说课" in zh and "禁用" in zh and "注意看" in zh
    assert "LESSON" in en and "BANNED" in en and "watch this" in en
    # 解说课对两种风格都给（讲的是结构，不是情绪）
    assert "LESSON" in select_system_prompt("en", "analyst")
    assert "analyst" in select_system_prompt("en", "analyst").lower()
    assert "JSON" in select_system_prompt("en", "unknown-style")


def test_system_prompt_picks_reference_by_keywords():
    ref = "\n".join([
        "they are rotating now", "smokes going down mid", "quiet round so far", "nothing happening here",
        "HE IS ALONE IN THE CLUTCH", "one versus two and the bomb is down", "HE DOES IT, WHAT A CLUTCH",
        "back to the analysts desk", "we will take a break", "see you after the break", "more filler text here",
    ] * 30)
    prompt = select_system_prompt("en", "hype", ref, keywords=["clutch", "bomb is down"])
    assert "REFERENCE CAST" in prompt
    excerpt = prompt.split("<<<", 1)[1]
    assert "CLUTCH" in excerpt
    assert "analysts desk" not in excerpt.split("\n…\n")[0]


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
    assert len(script.lines) == 2  # 模型少给了一句：按口播位顺序对齐，不补
    assert [l.kind for l in script.lines] == ["open", "call"]
    assert len(script.lines[0].text) <= chars_budget(script.lines[0].window_sec, "zh")
    assert script.lines[1].text.startswith("三杀")  # 短窗口按预算裁到标点
    assert len(script.lines[1].text) <= fit_limit(chars_budget(script.lines[1].window_sec, "zh"))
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
    assert [l.kind for l in script.lines] == ["open", "call", "call", "payoff"]
    assert script.tail_sec == 0.0


def test_build_script_reports_planned_tail():
    script = asyncio.run(build_script(_facts(duration_sec=10.0), "en", None, tail_max_sec=3.0))
    assert script.lines[-1].kind == "payoff"
    assert 0 < script.tail_sec <= 3.0


def test_build_script_passes_keywords_and_situation_to_llm():
    calls = []
    writer = _writer(json.dumps({"lines": ["a", "b", "c", "d"]}), calls)
    sit = Situation(score_own=12, score_opp=12, economy_own="eco", economy_opp="full",
                    kills=[KillDetail(video_sec=5.2, victim="a", alive_own=1, alive_opp=2)])
    asyncio.run(build_script(_facts(situation=sit), "en", writer))
    system = calls[0]["messages"][0]["content"]
    user = calls[0]["messages"][1]["content"]
    assert "CLUTCH" in user and "12-12" in user
    assert calls[0]["max_tokens"] >= 600
    assert "LESSON" in system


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
