"""解说词生成：按片段时长与击杀轴规划落点，再用 LLM 写词（失败则模板兜底）。

每条片段最多两句：
- ``intro``  片段开头（0.6s 起）铺垫局势，尽量在第一杀之前说完
- ``payoff`` 最后一杀之后的反应，若片段尾部没有余量则省略

字数预算由落点窗口反推（中文约 4.2 字 / 秒，英文约 2.6 词 / 秒），
超预算的句子会被截到标点边界，确保配音不会盖过画面节奏。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from ..llm_compat import (
    completion_extra_body,
    completion_temperature,
    message_text,
    normalize_llm_base_url,
)

logger = logging.getLogger(__name__)

SUPPORTED_LANGUAGES = ("zh", "en")

# 语速估计（略保守，给 TTS 的停顿留余量）
ZH_CHARS_PER_SEC = 4.2
EN_WORDS_PER_SEC = 2.6
EN_CHARS_PER_WORD = 5.6  # 含空格

INTRO_START_SEC = 0.6
PAYOFF_GAP_SEC = 0.5
TAIL_MARGIN_SEC = 0.3
MIN_SLOT_SEC = 1.5
MAX_INTRO_SEC = 10.0
MAX_PAYOFF_SEC = 8.0


@dataclass
class CommentarySlot:
    kind: str  # "intro" | "payoff"
    at_sec: float
    window_sec: float


@dataclass
class ClipFacts:
    clip_id: int
    duration_sec: float
    category: str = "highlight"
    map_name: str = "unknown"
    round: Optional[int] = None
    player: str = ""
    weapon: str = ""
    kill_count: int = 0
    victims: list[str] = field(default_factory=list)
    killer_name: Optional[str] = None
    tags: list[str] = field(default_factory=list)
    kill_markers: list[dict[str, Any]] = field(default_factory=list)
    existing_comment: Optional[str] = None


@dataclass
class CommentaryLine:
    kind: str
    text: str
    at_sec: float
    window_sec: float


@dataclass
class CommentaryScript:
    language: str
    lines: list[CommentaryLine]
    source: str  # "llm" | "template"


# ─── 语言 ────────────────────────────────────────────────────────────────────

def resolve_commentary_language(option: Optional[str], config_locale: str = "auto") -> str:
    """``auto`` 跟随界面语言；其余只接受 zh / en。"""
    opt = (option or "auto").strip().lower()
    if opt in SUPPORTED_LANGUAGES:
        return opt
    from ..env_utils import resolve_effective_locale

    resolved = resolve_effective_locale(config_locale or "auto")
    return resolved if resolved in SUPPORTED_LANGUAGES else "zh"


# ─── 预算与落点 ──────────────────────────────────────────────────────────────

def chars_budget(window_sec: float, language: str) -> int:
    window = max(0.0, float(window_sec))
    if language == "en":
        return max(8, int(window * EN_WORDS_PER_SEC * EN_CHARS_PER_WORD * 0.9))
    return max(4, int(window * ZH_CHARS_PER_SEC * 0.9))


def estimate_speech_sec(text: str, language: str) -> float:
    t = (text or "").strip()
    if not t:
        return 0.0
    if language == "en":
        words = max(1, len(t.split()))
        return words / EN_WORDS_PER_SEC
    return len(t) / ZH_CHARS_PER_SEC


def _marker_secs(facts: ClipFacts) -> list[float]:
    out: list[float] = []
    for m in facts.kill_markers or []:
        try:
            v = float(m.get("video_sec"))
        except (TypeError, ValueError, AttributeError):
            continue
        if 0.0 < v < facts.duration_sec:
            out.append(v)
    return sorted(out)


def plan_slots(facts: ClipFacts) -> list[CommentarySlot]:
    dur = float(facts.duration_sec or 0.0)
    if dur < MIN_SLOT_SEC + INTRO_START_SEC:
        return []
    marks = _marker_secs(facts)
    slots: list[CommentarySlot] = []

    if not marks:
        window = min(MAX_INTRO_SEC, dur - INTRO_START_SEC - TAIL_MARGIN_SEC)
        if window >= MIN_SLOT_SEC:
            slots.append(CommentarySlot("intro", INTRO_START_SEC, round(window, 3)))
        return slots

    first, last = marks[0], marks[-1]
    # 开场：尽量在第一杀之前说完；没空间就压到片段前 45%
    intro_window = first - INTRO_START_SEC - 0.2
    if intro_window < MIN_SLOT_SEC:
        intro_window = dur * 0.45 - INTRO_START_SEC
    intro_window = min(MAX_INTRO_SEC, intro_window)
    if intro_window >= MIN_SLOT_SEC:
        slots.append(CommentarySlot("intro", INTRO_START_SEC, round(intro_window, 3)))

    payoff_at = last + PAYOFF_GAP_SEC
    payoff_window = min(MAX_PAYOFF_SEC, dur - payoff_at - TAIL_MARGIN_SEC)
    if payoff_window >= MIN_SLOT_SEC:
        slots.append(CommentarySlot("payoff", round(payoff_at, 3), round(payoff_window, 3)))
    return slots


# ─── 文本裁剪 ────────────────────────────────────────────────────────────────

_ZH_BREAKS = "。！？；，、"
_EN_BREAKS = ".!?;,"


def fit_text(text: str, budget: int, language: str) -> str:
    t = re.sub(r"\s+", " ", (text or "").strip())
    if len(t) <= budget:
        return t
    cut = t[:budget]
    breaks = _EN_BREAKS if language == "en" else _ZH_BREAKS
    best = max(cut.rfind(ch) for ch in breaks)
    if best >= budget // 2:
        return cut[: best + 1].strip()
    if language == "en":
        sp = cut.rfind(" ")
        if sp >= budget // 2:
            return cut[:sp].rstrip(",;") + "."
    # 没有合适的标点：硬截并补句号，总长不超过预算
    return cut[: max(1, budget - 1)].rstrip("，、；,; ") + ("。" if language == "zh" else ".")


# ─── 武器名 ──────────────────────────────────────────────────────────────────

_WEAPON_NAMES: dict[str, str] = {
    "ak47": "AK-47", "m4a1": "M4A4", "m4a1_silencer": "M4A1-S", "awp": "AWP", "ssg08": "鸟狙",
    "deagle": "沙鹰", "glock": "格洛克", "usp_silencer": "USP", "hkp2000": "P2000", "p250": "P250",
    "fiveseven": "FN57", "tec9": "Tec-9", "cz75a": "CZ75", "revolver": "左轮", "elite": "双枪",
    "mac10": "MAC-10", "mp9": "MP9", "mp7": "MP7", "mp5sd": "MP5", "ump45": "UMP", "p90": "P90", "bizon": "野牛",
    "famas": "法玛斯", "galilar": "加利尔", "aug": "AUG", "sg556": "SG553", "scar20": "SCAR-20", "g3sg1": "G3SG1",
    "nova": "新星", "xm1014": "XM1014", "mag7": "MAG-7", "sawedoff": "截短霰弹", "m249": "M249", "negev": "内格夫",
    "knife": "刀", "bayonet": "刀", "taser": "电击枪", "hegrenade": "手雷", "inferno": "燃烧弹", "molotov": "燃烧弹",
    "incgrenade": "燃烧弹", "decoy": "诱饵弹", "flashbang": "闪光弹", "smokegrenade": "烟雾弹", "zeus": "电击枪",
}
_WEAPON_NAMES_EN: dict[str, str] = {
    "ssg08": "Scout", "deagle": "Deagle", "glock": "Glock", "usp_silencer": "USP-S", "revolver": "R8",
    "elite": "Dual Berettas", "bizon": "PP-Bizon", "famas": "FAMAS", "galilar": "Galil", "nova": "Nova",
    "sawedoff": "Sawed-Off", "knife": "knife", "bayonet": "knife", "taser": "Zeus", "zeus": "Zeus",
    "hegrenade": "HE grenade", "inferno": "molotov", "molotov": "molotov", "incgrenade": "incendiary",
    "decoy": "decoy", "flashbang": "flashbang", "smokegrenade": "smoke",
}


def weapon_display_name(weapon: str, language: str) -> str:
    key = (weapon or "").strip().lower().removeprefix("weapon_")
    if not key:
        return ""
    if key.startswith("knife") or key in ("bayonet", "karambit", "butterfly"):
        key = "knife"
    if language == "en":
        return _WEAPON_NAMES_EN.get(key) or _WEAPON_NAMES.get(key, key.upper() if len(key) <= 4 else key)
    return _WEAPON_NAMES.get(key, key.upper())


# ─── 模板兜底 ────────────────────────────────────────────────────────────────

_ZH_PAYOFF_BY_KILLS = {
    1: "一枪解决，干净利落！",
    2: "双杀到手，节奏起来了！",
    3: "三杀！这波太稳了！",
    4: "四杀！根本拦不住！",
    5: "五杀！ACE！全场起立！",
}
_EN_PAYOFF_BY_KILLS = {
    1: "One shot, clean and done!",
    2: "Double kill, the tempo is rolling!",
    3: "Triple kill! Ice cold!",
    4: "Quad kill! Nobody can stop this!",
    5: "ACE! Five for five, unbelievable!",
}


def template_lines(facts: ClipFacts, slots: list[CommentarySlot], language: str) -> list[str]:
    player = facts.player or ("这位选手" if language == "zh" else "our player")
    weapon = weapon_display_name(facts.weapon, language)
    rnd = facts.round
    kills = int(facts.kill_count or 0)
    cat = (facts.category or "highlight").lower()
    out: list[str] = []
    for slot in slots:
        if language == "en":
            if slot.kind == "intro":
                lead = f"Round {rnd}, " if rnd else ""
                if cat == "highlight":
                    text = f"{lead}eyes on {player}" + (f" with the {weapon}." if weapon else ".")
                elif cat == "fail":
                    text = f"{lead}watch {player} here, this is about to go wrong."
                elif cat == "meme_death":
                    text = f"{lead}{player} is back in the lab for another experiment."
                else:
                    text = f"Here comes {player}'s highlight reel."
            else:
                if cat == "highlight":
                    text = _EN_PAYOFF_BY_KILLS.get(min(kills, 5), "What a play!")
                elif cat == "fail":
                    text = f"And {facts.killer_name} sends them packing." if facts.killer_name else "And that is a classic throw."
                elif cat == "meme_death":
                    text = "Another glorious sacrifice for science."
                else:
                    text = "That is how you run a round."
        else:
            if slot.kind == "intro":
                lead = f"第{rnd}回合，" if rnd else ""
                if cat == "highlight":
                    text = f"{lead}看{player}" + (f"的{weapon}。" if weapon else "这一波。")
                elif cat == "fail":
                    text = f"{lead}注意看{player}，这波要出事了。"
                elif cat == "meme_death":
                    text = f"{lead}{player}又进实验室研发了。"
                else:
                    text = f"{player}的集锦来了。"
            else:
                if cat == "highlight":
                    text = _ZH_PAYOFF_BY_KILLS.get(min(kills, 5), "漂亮！")
                elif cat == "fail":
                    text = f"被{facts.killer_name}送走了，经典下饭。" if facts.killer_name else "就这么送了，经典下饭。"
                elif cat == "meme_death":
                    text = "又一次光荣牺牲，研发继续。"
                else:
                    text = "这回合打得太漂亮了。"
        out.append(fit_text(text, chars_budget(slot.window_sec, language), language))
    return out


# ─── LLM ─────────────────────────────────────────────────────────────────────

_SYSTEM_ZH = """你是 CS2 赛事解说员，正在为一段比赛精彩片段配口播。{style}
【规则】
- 用口语，短句，有情绪，像现场解说而不是书面点评；不要网络黑话缩写，不要表情符号。
- 严格按给定的句数和每句字数上限输出：第 1 句是片段开场铺垫（画面刚开始，击杀还没发生），第 2 句（如有）是最后一次击杀之后的反应。
- 只能使用提供的事实（选手、武器、击杀数、受害者、回合、标签），不要编造比分或战术细节。
- 只输出一行合法 JSON：{{"lines": ["第一句", "第二句"]}}，不要 markdown，不要多余文字。"""

_SYSTEM_EN = """You are a CS2 esports caster voicing over a highlight clip. {style}
Rules:
- Spoken, punchy, emotional sentences — live commentary, not written analysis. No slang abbreviations, no emoji.
- Output exactly the requested number of lines and respect each character limit: line 1 opens the clip (before any kill happens), line 2 (if requested) reacts right after the final kill.
- Use only the facts provided (player, weapon, kill count, victims, round, tags). Do not invent scores or tactics.
- Output a single line of valid JSON only: {{"lines": ["first line", "second line"]}}. No markdown, no extra text."""

_STYLE = {
    ("zh", "hype"): "风格：激情、节奏快，高光往高了夸，下饭片段用调侃但不恶毒的语气。",
    ("zh", "analyst"): "风格：冷静专业，像分析师一样点出关键决策，语气克制。",
    ("en", "hype"): "Style: high energy, fast pace, hype up highlights; for fails use playful but not cruel teasing.",
    ("en", "analyst"): "Style: calm and professional, point out the key decision like an analyst, measured tone.",
}

_CATEGORY_LABEL = {
    "zh": {"highlight": "高光", "fail": "下饭（被击杀）", "meme_death": "梗死亡（反复送）", "compilation": "回合合集"},
    "en": {"highlight": "highlight", "fail": "fail (gets killed)", "meme_death": "meme death (repeat feeder)", "compilation": "round compilation"},
}


def select_system_prompt(language: str, style: str) -> str:
    lang = "en" if language == "en" else "zh"
    st = style if style in ("hype", "analyst") else "hype"
    base = _SYSTEM_EN if lang == "en" else _SYSTEM_ZH
    return base.format(style=_STYLE[(lang, st)])


def build_user_message(facts: ClipFacts, slots: list[CommentarySlot], language: str) -> str:
    lang = "en" if language == "en" else "zh"
    labels = _CATEGORY_LABEL[lang]
    weapon = weapon_display_name(facts.weapon, lang)
    kills_desc: list[str] = []
    for m in facts.kill_markers or []:
        try:
            sec = float(m.get("video_sec"))
        except (TypeError, ValueError, AttributeError):
            continue
        victim = str(m.get("victim") or "?")
        w = weapon_display_name(str(m.get("weapon") or ""), lang)
        hs = bool(m.get("headshot"))
        if lang == "en":
            kills_desc.append(f"{sec:.1f}s kill {victim}" + (f" with {w}" if w else "") + (" (headshot)" if hs else ""))
        else:
            kills_desc.append(f"{sec:.1f}秒 击杀 {victim}" + (f"（{w}）" if w else "") + ("，爆头" if hs else ""))
    limits = []
    for i, s in enumerate(slots, 1):
        budget = chars_budget(s.window_sec, lang)
        if lang == "en":
            limits.append(f"line {i} ({s.kind}): max {budget} characters, about {s.window_sec:.1f}s of speech")
        else:
            limits.append(f"第{i}句（{s.kind}）：不超过 {budget} 字，约 {s.window_sec:.1f} 秒")
    if lang == "en":
        return (
            f"Clip type: {labels.get(facts.category, facts.category)}\n"
            f"Map: {facts.map_name}\nRound: {facts.round if facts.round else 'unknown'}\n"
            f"Player: {facts.player or 'unknown'}\nWeapon: {weapon or 'unknown'}\n"
            f"Kill count: {facts.kill_count}\nVictims: {', '.join(facts.victims) or 'none'}\n"
            f"Killed by: {facts.killer_name or 'n/a'}\nTags: {', '.join(facts.tags) or 'none'}\n"
            f"Clip length: {facts.duration_sec:.1f}s\nKill timeline: {'; '.join(kills_desc) or 'n/a'}\n"
            f"Existing AI comment (reference only): {facts.existing_comment or 'none'}\n"
            f"Write {len(slots)} line(s):\n" + "\n".join(limits) +
            "\nReturn JSON: {\"lines\": [...]}"
        )
    return (
        f"片段类型: {labels.get(facts.category, facts.category)}\n"
        f"地图: {facts.map_name}\n回合: {facts.round if facts.round else '未知'}\n"
        f"目标选手: {facts.player or '未知'}\n武器: {weapon or '未知'}\n"
        f"击杀数: {facts.kill_count}\n受害者: {'、'.join(facts.victims) or '无'}\n"
        f"击杀目标选手的人: {facts.killer_name or '无'}\n标签: {'、'.join(facts.tags) or '无'}\n"
        f"片段时长: {facts.duration_sec:.1f} 秒\n击杀轴: {'；'.join(kills_desc) or '无'}\n"
        f"已有 AI 锐评（仅供参考）: {facts.existing_comment or '无'}\n"
        f"请写 {len(slots)} 句：\n" + "\n".join(limits) +
        "\n只输出 JSON：{\"lines\": [...]}"
    )


def parse_lines_json(text: str) -> Optional[list[str]]:
    raw = (text or "").strip()
    if not raw:
        return None
    raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s*```$", "", raw)
    candidates = [raw]
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    if m:
        candidates.append(m.group(0))
    for cand in candidates:
        try:
            obj = json.loads(cand)
        except json.JSONDecodeError:
            continue
        lines = obj.get("lines") if isinstance(obj, dict) else obj
        if isinstance(lines, list):
            cleaned = [re.sub(r"\s+", " ", str(x)).strip() for x in lines if str(x).strip()]
            return cleaned or None
    return None


class CommentaryScriptWriter:
    """OpenAI 兼容 Chat Completions：把片段事实写成口播句子。"""

    def __init__(
        self,
        api_key: str,
        base_url: Optional[str],
        model_name: str,
        *,
        timeout_seconds: float = 40.0,
        style: str = "hype",
    ):
        from openai import AsyncOpenAI, DefaultAsyncHttpxClient

        from ..tls import public_ssl_context

        key = (api_key or "").strip()
        if not key or key.startswith("****"):
            raise ValueError("CommentaryScriptWriter: invalid or masked api_key")
        bu = normalize_llm_base_url((base_url or "").strip() or None)
        self._client = AsyncOpenAI(
            api_key=key,
            base_url=bu,
            timeout=timeout_seconds,
            http_client=DefaultAsyncHttpxClient(verify=public_ssl_context()),
        )
        self._model = (model_name or "").strip() or "gpt-4o-mini"
        self._base_url = bu
        self._timeout = timeout_seconds
        self._style = style

    @classmethod
    def from_llm_config(cls, llm: Any, **kwargs: Any) -> "CommentaryScriptWriter":
        import os

        from ..env_utils import llm_base_url_is_local_host

        key = (getattr(llm, "api_key", "") or "").strip()
        if not key and llm_base_url_is_local_host(getattr(llm, "base_url", None)):
            key = (os.environ.get("CS2_INSIGHT_LOCAL_LLM_API_KEY") or "local").strip() or "local"
        return cls(api_key=key, base_url=getattr(llm, "base_url", None), model_name=getattr(llm, "model", ""), **kwargs)

    async def write(self, facts: ClipFacts, slots: list[CommentarySlot], language: str) -> Optional[list[str]]:
        if not slots:
            return []
        create_kwargs: dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": select_system_prompt(language, self._style)},
                {"role": "user", "content": build_user_message(facts, slots, language)},
            ],
            "temperature": completion_temperature(self._model, self._base_url, 0.8),
            "max_tokens": 300,
        }
        extra_body = completion_extra_body(self._model, self._base_url)
        if extra_body:
            create_kwargs["extra_body"] = extra_body
        try:
            resp = await asyncio.wait_for(self._client.chat.completions.create(**create_kwargs), timeout=self._timeout + 5.0)
        except Exception as exc:  # noqa: BLE001 — 任何失败都回退模板
            logger.warning("commentary LLM failed for clip %s: %s", facts.clip_id, exc)
            return None
        choice = resp.choices[0] if getattr(resp, "choices", None) else None
        lines = parse_lines_json(message_text(choice.message if choice else None))
        if not lines:
            logger.warning("commentary LLM returned unparseable output for clip %s", facts.clip_id)
            return None
        return lines


# ─── 组装 ────────────────────────────────────────────────────────────────────

def facts_from_row(row: dict[str, Any], *, duration_sec: Optional[float] = None) -> ClipFacts:
    """从 recorded_clips 行（clip_meta 已展平）提取解说需要的事实。"""
    dur = duration_sec
    if dur is None:
        try:
            dur = float(row.get("duration_sec") or 0.0)
        except (TypeError, ValueError):
            dur = 0.0
    try:
        rnd = int(row.get("round")) if row.get("round") is not None else None
    except (TypeError, ValueError):
        rnd = None
    try:
        kills = int(row.get("kill_count") or 0)
    except (TypeError, ValueError):
        kills = 0
    victims = row.get("victims") if isinstance(row.get("victims"), list) else []
    tags = row.get("context_tags") if isinstance(row.get("context_tags"), list) else []
    markers = row.get("kill_markers") if isinstance(row.get("kill_markers"), list) else []
    player = str(row.get("target_player") or row.get("player_name") or "").strip()
    return ClipFacts(
        clip_id=int(row.get("id") or 0),
        duration_sec=float(dur or 0.0),
        category=str(row.get("category") or "highlight"),
        map_name=str(row.get("map_name") or "unknown"),
        round=rnd,
        player=player,
        weapon=str(row.get("weapon_used") or ""),
        kill_count=kills,
        victims=[str(v) for v in victims],
        killer_name=(str(row["killer_name"]) if row.get("killer_name") else None),
        tags=[str(t) for t in tags],
        kill_markers=[m for m in markers if isinstance(m, dict)],
        existing_comment=(str(row["ai_commentary"]) if row.get("ai_commentary") else None),
    )


async def build_script(
    facts: ClipFacts,
    language: str,
    writer: Optional[CommentaryScriptWriter] = None,
) -> CommentaryScript:
    lang = "en" if language == "en" else "zh"
    slots = plan_slots(facts)
    if not slots:
        return CommentaryScript(language=lang, lines=[], source="template")
    texts: Optional[list[str]] = None
    source = "template"
    if writer is not None:
        texts = await writer.write(facts, slots, lang)
        if texts:
            source = "llm"
    if not texts:
        texts = template_lines(facts, slots, lang)
    lines: list[CommentaryLine] = []
    for slot, text in zip(slots, texts):
        fitted = fit_text(text, chars_budget(slot.window_sec, lang), lang)
        if fitted:
            lines.append(CommentaryLine(kind=slot.kind, text=fitted, at_sec=slot.at_sec, window_sec=slot.window_sec))
    return CommentaryScript(language=lang, lines=lines, source=source)
