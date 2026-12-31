"""解说词生成：把一段片段当成一小段连续的赛事解说来写，而不是两句口号。

口播位按击杀轴切成连续的几段（每段都是上一段的延续）：
- ``open``    片段开头：交代局势——比分、阵营、经济、谁拿什么枪；允许一直说到第一杀落地后一点
- ``call``    每一杀之后、下一杀之前：喊刚发生的事（谁、用什么、怎么死的），有空间就带一句局面变化
- ``payoff``  最后一杀之后：收口——这波对回合、对比赛意味着什么；允许把片段最后一帧定格延长（tail）给它留够时间
字数预算由窗口反推（中文约 4.2 字 / 秒，英文约 2.6 词 / 秒），超预算先交给 TTS 提速，再截到标点边界。
局势事实（比分、经济、存活、炸弹、时钟）来自 demo 解析结果，见 ``situation.py``。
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
from .situation import Situation, describe_situation, situation_keywords

logger = logging.getLogger(__name__)

SUPPORTED_LANGUAGES = ("zh", "en")
SLOT_KINDS = ("open", "call", "payoff")

# 语速估计（略保守，给 TTS 的停顿留余量）
ZH_CHARS_PER_SEC = 4.8   # 赛事解说语速偏快；再长交给 TTS 提速
EN_WORDS_PER_SEC = 2.6
EN_CHARS_PER_WORD = 5.6  # 含空格

OPEN_START_SEC = 0.4      # 片头留一点空，别和转场撞上
OPEN_OVERRUN_SEC = 1.5    # 开场铺垫允许压到第一杀落地之后多久（真人解说就是边说边看枪响）
CALL_DELAY_SEC = 0.3      # 击杀落地后多久开口
CALL_OVERRUN_SEC = 0.6    # 一句 call 允许压到下一杀落地后多久
SLOT_GAP_SEC = 0.15       # 相邻口播位之间至少留的空
TAIL_MARGIN_SEC = 0.3     # 片尾（含定格）留白
MIN_CLIP_SEC = 2.0
MIN_OPEN_SEC = 1.2
MIN_CALL_SEC = 1.6
MIN_PAYOFF_SEC = 1.0
MAX_OPEN_SEC = 12.0
MAX_CALL_SEC = 8.0
MAX_PAYOFF_SEC = 10.0
MAX_TAIL_SEC = 4.0        # 定格延长的上限


@dataclass
class CommentarySlot:
    kind: str  # open | call | payoff
    at_sec: float
    window_sec: float
    # 这段开口时已经落地、还没被喊过的击杀序号范围（1 起，含两端）；0 = 没有
    kills_from: int = 0
    kills_to: int = 0
    # 这段说话期间会落地的下一杀序号；0 = 没有
    next_kill: int = 0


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
    demo_path: str = ""
    situation: Optional[Situation] = None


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
    source: str  # "llm" | "template" | "manual"
    tail_sec: float = 0.0  # 收口句最多允许把片尾定格延长多少秒（0 = 不延长）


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


def fit_limit(budget_chars: int) -> int:
    """裁剪线：比目标预算多留 25%（TTS 最多提速 35% 能消化），别把好句子剪成半截。"""
    return int(budget_chars) + max(4, int(budget_chars) // 4)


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


def _marker_victims(facts: ClipFacts) -> list[str]:
    out: list[str] = []
    for m in facts.kill_markers or []:
        try:
            v = float(m.get("video_sec"))
        except (TypeError, ValueError, AttributeError):
            continue
        if 0.0 < v < facts.duration_sec:
            out.append((v, str(m.get("victim") or "")))
    return [name for _, name in sorted(out, key=lambda x: x[0])]


def plan_slots(facts: ClipFacts, tail_max_sec: float = 0.0) -> list[CommentarySlot]:
    """按击杀轴切出连续的口播位。``tail_max_sec`` 是允许把片尾定格延长的上限，只给收口句用。"""
    dur = float(facts.duration_sec or 0.0)
    if dur < MIN_CLIP_SEC:
        return []
    tail = max(0.0, min(MAX_TAIL_SEC, float(tail_max_sec or 0.0)))
    end_limit = dur + tail - TAIL_MARGIN_SEC
    marks = _marker_secs(facts)
    slots: list[CommentarySlot] = []

    if not marks:
        window = min(MAX_OPEN_SEC, end_limit - OPEN_START_SEC)
        if window >= MIN_OPEN_SEC:
            slots.append(CommentarySlot("open", OPEN_START_SEC, round(window, 3)))
        return slots

    n = len(marks)
    # 开场：允许压到第一杀落地后一点；但如果第二杀跟得紧，就给第一句 call 留出最小窗口
    open_end = marks[0] + OPEN_OVERRUN_SEC
    if n > 1:
        open_end = min(open_end, max(marks[0] + CALL_DELAY_SEC, marks[1] + CALL_OVERRUN_SEC - MIN_CALL_SEC - SLOT_GAP_SEC))
    open_end = min(open_end, end_limit)
    open_window = min(MAX_OPEN_SEC, open_end - OPEN_START_SEC)
    prev_end = OPEN_START_SEC
    if open_window >= MIN_OPEN_SEC:
        slots.append(CommentarySlot("open", OPEN_START_SEC, round(open_window, 3), next_kill=1))
        prev_end = OPEN_START_SEC + open_window

    # 每一杀之后喊一句；太挤的就并进下一句
    pending_from = 1
    for i in range(n - 1):
        start = max(marks[i] + CALL_DELAY_SEC, prev_end + SLOT_GAP_SEC)
        end = min(marks[i + 1] + CALL_OVERRUN_SEC, end_limit)
        window = min(MAX_CALL_SEC, end - start)
        if window + 1e-6 < MIN_CALL_SEC:
            continue
        slots.append(CommentarySlot(
            "call", round(start, 3), round(window, 3),
            kills_from=pending_from, kills_to=i + 1, next_kill=i + 2,
        ))
        prev_end = start + window
        pending_from = i + 2

    # 收口：最后一杀之后，可以借定格尾巴
    start = max(marks[-1] + CALL_DELAY_SEC, prev_end + SLOT_GAP_SEC)
    window = min(MAX_PAYOFF_SEC, end_limit - start)
    if window + 1e-6 >= MIN_PAYOFF_SEC:
        slots.append(CommentarySlot("payoff", round(start, 3), round(window, 3), kills_from=pending_from, kills_to=n))
    return slots


def planned_tail_sec(slots: list[CommentarySlot], duration_sec: float) -> float:
    """口播位规划实际用到的定格延长量（收口句窗口超出片尾的部分）。"""
    if not slots:
        return 0.0
    last = slots[-1]
    over = last.at_sec + last.window_sec + TAIL_MARGIN_SEC - float(duration_sec or 0.0)
    return round(max(0.0, over), 3)


# ─── 文本裁剪 ────────────────────────────────────────────────────────────────

_ZH_BREAKS = "。！？；，、"
_EN_BREAKS = ".!?;,"
_EN_DANGLING = frozenset("a an the and but or with on in to of for at just now then as his her their".split())


def fit_text(text: str, budget: int, language: str) -> str:
    t = re.sub(r"\s+", " ", (text or "").strip())
    if len(t) <= budget:
        return t
    cut = t[:budget]
    # 先找完整句子的结尾（感叹/问/句号）：哪怕只保留前三分之一，也比半句话强
    enders = "!?." if language == "en" else "！？。"
    end_at = max(cut.rfind(ch) for ch in enders)
    if end_at >= max(3, budget // 3):
        return cut[: end_at + 1].strip()
    breaks = _EN_BREAKS if language == "en" else _ZH_BREAKS
    best = max(cut.rfind(ch) for ch in breaks)
    if best >= budget // 2:
        kept = cut[: best + 1].strip()
        # 截在逗号上会让 TTS 读出悬空的半句，换成感叹号收口
        if kept.endswith((",", ";")):
            kept = kept[:-1].rstrip() + "!"
        elif kept.endswith(("，", "、", "；")):
            kept = kept[:-1].rstrip() + "！"
        return kept
    if language == "en":
        sp = cut.rfind(" ")
        if sp >= budget // 2:
            words = cut[:sp].rstrip(",;").split()
            while len(words) > 1 and words[-1].lower().strip(",;") in _EN_DANGLING:
                words.pop()
            return " ".join(words).rstrip(",;") + "."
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


_WEAPON_ALIASES: dict[str, str] = {
    "m4a1s": "m4a1_silencer", "m4a4": "m4a1", "usps": "usp_silencer", "usp": "usp_silencer", "deserteagle": "deagle",
    "glock18": "glock", "fiveseven": "fiveseven", "cz75auto": "cz75a", "cz75": "cz75a", "r8revolver": "revolver",
    "dualberettas": "elite", "ppbizon": "bizon", "galil": "galilar", "galilar": "galilar", "sg553": "sg556",
    "scout": "ssg08", "sawedoff": "sawedoff", "zeusx27": "taser", "hegrenade": "hegrenade", "molotov": "molotov",
    "incendiary": "incgrenade", "smoke": "smokegrenade", "mp5": "mp5sd", "ump": "ump45",
}
_WEAPON_KEY_BY_DISPLAY: dict[str, str] = {}
for _k, _v in list(_WEAPON_NAMES.items()) + list(_WEAPON_NAMES_EN.items()):
    _WEAPON_KEY_BY_DISPLAY.setdefault(_v.lower().replace(" ", "").replace("-", ""), _k)
_WEAPON_KEY_BY_DISPLAY["沙漠之鹰"] = "deagle"


def weapon_display_name(weapon: str, language: str) -> str:
    key = (weapon or "").strip().lower().removeprefix("weapon_")
    if not key:
        return ""
    compact = key.replace(" ", "").replace("-", "").replace("_", "")
    if key not in _WEAPON_NAMES:
        key = _WEAPON_KEY_BY_DISPLAY.get(compact) or _WEAPON_ALIASES.get(compact) or (compact if compact in _WEAPON_NAMES else key)
    if key.startswith("knife") or key in ("bayonet", "karambit", "butterfly"):
        key = "knife"
    if language == "en":
        return _WEAPON_NAMES_EN.get(key) or _WEAPON_NAMES.get(key, key.upper() if len(key) <= 4 else key)
    return _WEAPON_NAMES.get(key, key.upper())


# ─── 模板兜底 ────────────────────────────────────────────────────────────────

# 没有 LLM 时的兜底：仍然按「局势 → 事件 → 意义」写，句子全部由事实拼出来，不喊口号。

def _join_fit(parts: list[str], budget: int, sep: str) -> str:
    """按顺序尽量多拼几段，装不下就停；至少保留第一段。"""
    parts = [p.strip() for p in parts if p and p.strip()]
    if not parts:
        return ""
    out = ""
    for p in parts:
        cand = p if not out else out + sep + p
        if len(cand) > budget:
            continue
        out = cand
    return out or min(parts, key=len)


def _score_phrase(sit: Optional[Situation], lang: str) -> str:
    if sit is None or sit.score_own is None or sit.score_opp is None:
        return ""
    if lang == "en":
        s = f"{sit.score_own}-{sit.score_opp}"
        if sit.match_point_opp:
            return f"{s}, match point against them"
        if sit.match_point_own:
            return f"{s}, match point"
        return s
    s = f"{sit.score_own}比{sit.score_opp}"
    if sit.match_point_opp:
        return f"{s}，对手赛点"
    if sit.match_point_own:
        return f"{s}，本方赛点"
    return s


def _economy_phrase(sit: Optional[Situation], lang: str) -> str:
    if sit is None or not (sit.economy_own or sit.economy_opp):
        return ""
    own, opp = sit.economy_own, sit.economy_opp
    if lang == "en":
        names = {"eco": "an eco", "pistol": "the pistol round", "force": "a force buy", "full": "a full buy"}
        opp_names = {"eco": "pistols", "force": "a half buy", "full": "rifles", "pistol": "pistols"}
        if own == "pistol":
            return "pistol round"
        if own and opp and own != opp:
            return f"{names.get(own, own)} against {opp_names.get(opp, opp)}"
        return names.get(own, own) if own else ""
    names = {"eco": "eco局", "pistol": "手枪局", "force": "强起", "full": "满配"}
    opp_names = {"eco": "手枪", "force": "半起", "full": "满配", "pistol": "手枪"}
    if own == "pistol":
        return "手枪局"
    if own and opp and own != opp:
        return f"{names.get(own, own)}打{opp_names.get(opp, opp)}"
    return names.get(own, own) if own else ""


def _kill_phrase(facts: ClipFacts, idx: int, lang: str, *, compact: bool = False) -> str:
    """第 idx 杀（1 起）的事实短句；``compact`` 只留最短的一句（收口前带一下用）。"""
    sit = facts.situation
    k = sit.kills[idx - 1] if sit and 0 < idx <= len(sit.kills) else None
    victims = _marker_victims(facts)
    victim = (k.victim if k else "") or (victims[idx - 1] if 0 < idx <= len(victims) else "")
    weapon = weapon_display_name((k.weapon if k else "") or facts.weapon, lang)
    hs = bool(k and k.headshot)
    flags = set(k.flags) if k else set()
    manner = ""
    if "through_smoke" in flags:
        manner = "through the smoke" if lang == "en" else "隔烟"
    elif "wallbang" in flags:
        manner = "through the wall" if lang == "en" else "穿墙"
    elif "noscope" in flags:
        manner = "no scope" if lang == "en" else "盲狙"
    alive = ""
    if k and k.alive_own is not None and k.alive_opp is not None:
        alive = f"{k.alive_own}v{max(0, k.alive_opp - 1)}" if lang == "en" else f"{k.alive_own}打{max(0, k.alive_opp - 1)}"
    if lang == "en":
        if compact:
            return f"{victim} down" if victim else "one more down"
        bits = [f"{victim} down" if victim else "one down"]
        if manner:
            bits.append(manner)
        if hs:
            bits.append("headshot")
        elif weapon:
            bits.append(f"with the {weapon}")
        if alive:
            bits.append(alive)
        return ", ".join(bits)
    # 中文预算紧：先说「怎么打的」，再说剩几打几，最后才是名字
    how = (weapon + ("爆头" if hs else "带走")) if weapon else ("爆头" if hs else "再拿一个")
    if manner:
        how = manner + how
    if compact:
        return how
    bits = [how]
    if alive:
        bits.append(alive)
    if victim:
        bits.append(f"{victim}倒下")
    return "，".join(bits)


def _payoff_heads(facts: ClipFacts, lang: str) -> list[str]:
    """收口句候选，从最完整到最短；模板按预算取第一条装得下的。"""
    sit = facts.situation
    player = facts.player or ("这位选手" if lang == "zh" else "our player")
    kills = int(facts.kill_count or 0)
    cat = (facts.category or "highlight").lower()
    cv = sit.clutch_vs if sit else None
    won = sit.round_won if sit else None
    if lang == "en":
        if cat == "fail":
            return [f"And {facts.killer_name} punishes it." if facts.killer_name else "And that is the punish.", "Punished."]
        if cat == "meme_death":
            return [f"{player} finds a new way to die.", "Another one."]
        if cv:
            core = f"{player} wins the 1v{cv}"
        elif kills >= 2:
            core = f"{ {2: 'Two', 3: 'Three', 4: 'Four', 5: 'All five'}.get(min(kills, 5), 'Two') } for {player}"
        else:
            core = f"The pick from {player}"
        if won is True:
            return [f"{core}, round won.", f"{core}.", "Round won."] + (["Match point denied."] if sit and sit.match_point_opp else [])
        if won is False:
            return [f"{core}, but the round is lost.", f"{core}.", "Not enough."]
        return [f"{core}."]
    if cat == "fail":
        return [f"被{facts.killer_name}惩罚了。" if facts.killer_name else "这波被惩罚了。", "被惩罚了。"]
    if cat == "meme_death":
        return [f"{player}又找到了新的死法。", "又送了。"]
    if cv:
        core = f"{player}一打{cv}拿下"
    elif kills >= 2:
        core = f"{player}{ {2: '两杀', 3: '三杀', 4: '四杀', 5: '五杀'}.get(min(kills, 5), '两杀') }"
    else:
        core = f"{player}拿到一个"
    if won is True:
        return [f"{core}，回合拿下。", f"{core}。", "回合拿下。"] + (["赛点局保住。"] if sit and sit.match_point_opp else [])
    if won is False:
        return [f"{core}，可惜回合丢了。", f"{core}。", "可惜没守住。"]
    return [f"{core}。"]


def template_lines(facts: ClipFacts, slots: list[CommentarySlot], language: str) -> list[str]:
    lang = "en" if language == "en" else "zh"
    player = facts.player or ("这位选手" if lang == "zh" else "our player")
    weapon = weapon_display_name((facts.situation.target_weapon if facts.situation and facts.situation.target_weapon else facts.weapon), lang)
    cat = (facts.category or "highlight").lower()
    sit = facts.situation
    out: list[str] = []
    for slot in slots:
        budget = chars_budget(slot.window_sec, lang)
        if slot.kind == "open":
            parts = []
            score = _score_phrase(sit, lang)
            econ = _economy_phrase(sit, lang)
            if lang == "en":
                if score:
                    parts.append(score[0].upper() + score[1:] + ".")
                if econ:
                    parts.append(econ[0].upper() + econ[1:] + ".")
                if cat == "highlight":
                    parts.append(f"{player} with the {weapon}." if weapon else f"{player} on the move.")
                elif cat == "fail":
                    parts.append(f"{player} pushes in, and this is about to go wrong.")
                elif cat == "meme_death":
                    parts.append(f"{player} is back for another experiment.")
                else:
                    parts.append(f"{player}'s round.")
                if sit and sit.side:
                    parts.append(f"{sit.side} side.")
                text = _join_fit(parts, budget, " ")
            else:
                if score:
                    parts.append(score + "。")
                if econ:
                    parts.append(econ + "。")
                if cat == "highlight":
                    parts.append(f"{player}手持{weapon}。" if weapon else f"{player}在动了。")
                elif cat == "fail":
                    parts.append(f"{player}往前压，这波要出事。")
                elif cat == "meme_death":
                    parts.append(f"{player}又进实验室了。")
                else:
                    parts.append(f"{player}的回合。")
                text = _join_fit(parts, budget, "")
        elif slot.kind == "call":
            # 每一杀的短句拆成小块按预算拼：预算紧时留「怎么打的」，有空间再补剩几打几和名字
            parts = []
            for i in range(slot.kills_from, slot.kills_to + 1) if slot.kills_from else []:
                parts.extend(_kill_phrase(facts, i, lang).split(", " if lang == "en" else "，"))
            text = _join_fit(parts, budget - 1, ", " if lang == "en" else "，")
            if text:
                text += "." if lang == "en" else "。"
        else:
            heads = _payoff_heads(facts, lang)
            head = next((h for h in heads if len(h) <= budget), min(heads, key=len))
            parts = [head]
            if slot.kills_from and cat == "highlight":
                # 收口前还没喊到的那一杀，有空间就带一下
                parts.append(_kill_phrase(facts, slot.kills_to, lang, compact=True) + ("." if lang == "en" else "。"))
            text = _join_fit(parts, budget, " " if lang == "en" else "")
        out.append(text if len(text) <= budget + 3 else fit_text(text, budget, lang))
    return out


# ─── LLM ─────────────────────────────────────────────────────────────────────

_SYSTEM_ZH = """你是 CS2 顶级赛事的现场解说，正在给一段十秒上下的精彩片段配一整段连续的口播。{style}
【你拿到的材料】一份局势数据（比分、阵营、经济、炸弹、时钟、每一杀的细节、存活人数、回合结果）和几个按时间切好的口播位。
【怎么写】
- 几句话要连成一段完整的解说：后一句接着前一句说，不重新起头，不重复报名字，听起来像一个人一口气说下来。
- 每一句都必须落在具体事实上：比分、经济、武器、谁倒下、剩几打几、时钟、下包、回合结果。能原样套到别的片段上的句子一律不要。
- 开场位交代"这回合为什么重要"和"他手里是什么"；击杀位喊刚刚发生的事；收口位说清这波对回合、对比赛意味着什么。
- 严格按每个口播位给出的字数上限写，宁短勿长。
- 禁用：注意看、看这波、来了、要击杀了、一个！两个！、数击杀、把"双杀/三杀"单独当一句、空洞的"太强了/离谱/不可思议"、任何网络黑话和表情符号。不要编造没有给出的血量、位置和战术。
- 只输出一行合法 JSON：{{"lines": ["第一段", "第二段", ...]}}，段数与口播位一致，不要 markdown，不要多余文字。"""

_SYSTEM_EN = """You are the play-by-play caster at a top-tier CS2 event, voicing one continuous piece of commentary over a highlight clip of about ten seconds. {style}
WHAT YOU GET: a situation sheet (score, side, economy, bomb, clock, every kill with details, players alive, round result) and a few speaking windows cut along the timeline.
HOW TO WRITE
- The segments form ONE continuous cast: each one continues the previous, no restarts, no re-introducing the player, as if one person said it in one breath.
- Every segment must stand on concrete facts: score, economy, weapon, who went down, numbers alive, clock, bomb, round result. If a sentence could be pasted onto any other clip, cut it.
- The opening window says why this round matters and what he is holding; a kill window calls what just happened; the closing window says what this did to the round and to the match.
- Respect each window's word limit strictly. Shorter beats longer.
- BANNED: "watch this", "look at this", "here we go", "let's go", "one! two!", counting kills, "double kill"/"triple kill" as a whole sentence, filler like "insane", "unbelievable", "what a play" on its own, slang abbreviations, emoji. Never invent HP, positions or tactics you were not given.
- Output a single line of valid JSON only: {{"lines": ["segment one", "segment two", ...]}}, exactly one string per window. No markdown, no extra text."""

_STYLE = {
    ("zh", "hype"): "风格：现场感强、情绪跟着枪响走，但靠事实把气氛顶上去，不靠喊口号。",
    ("zh", "analyst"): "风格：冷静专业，像分析席那样点出关键决策和局面变化，语气克制。",
    ("en", "hype"): "Style: live-arena energy, the voice rises with each kill, but the hype comes from the facts, not from slogans.",
    ("en", "analyst"): "Style: calm and professional like the analyst desk, point out the key decision and how the round state changed, measured tone.",
}

# 解说课：大型赛事解说怎么讲一段高光。教的是「结构」和「用事实造情绪」，不是口头禅。
_CASTER_LESSON = {
    "zh": """【解说课：一段高光是怎么被讲出来的】
一、三拍结构
  1. 局势：先让观众知道赌注——比分、哪一半、经济差、几打几。"6比12，对手赛点，满配打eco" 一句话就把分量立住。
  2. 过程：枪响就喊，喊的是具体的事——谁倒下、用什么、怎么打的（爆头、隔烟、穿墙、补枪）、现在变成几打几。
  3. 意义：最后一杀之后收口——这波换来了什么：回合拿下 / 没救回来、赛点保住 / 还是输了地图、残局 1 打 2 成了。
二、原则
  - 事实比形容词值钱。"eco局手里只有一把FN57" 比 "太离谱了" 有力一百倍。
  - 一句只说一件事，短句往前推；情绪体现在节奏和用词的重量上，而不是感叹号的数量（每段最多一个感叹号）。
  - 名字和枪说一次就够，后面用"他""这把AWP"。
  - 多杀是递进的"事"，不是递进的"数数"：第二杀要说清是在什么局面下来的（"2打4还敢架"），第三杀才配上大词。
  - 输掉的回合要诚实："不够" "没救回来"，但尊重这个操作本身。
  - 经济用人话：eco=手枪没甲，强起=半起，满配=步枪加道具；"一把沙鹰打五把步枪" 比 "经济局" 好。
  - 赛点、下包、时钟是现成的紧张感："包已下，二十秒，他一个人"。
三、禁区
  注意看 / 看这波 / 来了 / 要击杀了 / 一个！两个！/ 单独一句"双杀！" / 太强了 / 离谱 / 不可思议 / 全场起立（除非真有现场）/ 任何缩写黑话。
四、范例（看结构，别抄词）
  局势：6比12，对手赛点，本方CT满配，对面eco只有手枪；DJHB拿AWP，第一杀 2.0 秒爆头，第二杀 5.5 秒，6.1 秒被AK打死，回合输。
  → ["6比12，对手赛点，对面全是手枪，DJHB这把AWP必须守住。", "先一枪爆头，再一个，5打4变成2打3。", "可惜george12的AK从背后把他带走，赛点局还是没守下来。"]
  局势：3比10，本方eco只有FN57，对面强起；两杀，回合赢。
  → ["3比10，本方eco，DJHB手里只有一把FN57。", "kyrodis倒下，紧接着Leem0爆头，4打2。", "手枪打强起拿下这一回合，翻盘从这里开始。"]""",
    "en": """LESSON: how a top-tier caster tells a highlight
I. Three beats
  1. Stakes: tell the viewer what is on the line first: score, which half, the economy gap, numbers alive. "6-12, match point against them, full buy into an eco" settles the weight in one breath.
  2. Action: call the kill as the gun fires, and call concrete things: who went down, with what, how (headshot, through the smoke, wallbang, the trade), and what it is now: 2v3, 1v2.
  3. Meaning: after the last kill, land it: what did this buy: round won / not enough, match point denied / map still lost, the 1v2 converted.
II. Principles
  - Facts outrank adjectives. "On an eco with nothing but a Five-Seven" beats "insane" a hundred times.
  - One thing per sentence, short clauses pushing forward; the emotion lives in rhythm and in the weight of the words, not in exclamation marks (one per segment at most).
  - Name and weapon once, then "he", "the AWP".
  - A multi-kill is an escalation of events, not of counting: the second kill is called with its context ("2v4 and he still holds the angle"), only the third earns the big words.
  - Lost rounds get honesty: "not enough", "can't save it", while respecting the play.
  - Economy in plain words: eco = pistols, no armour; force = half buy; full = rifles and utility. "A Deagle against five rifles" beats "an eco round".
  - Match point, bomb down, the clock are ready-made tension: "bomb is down, twenty seconds, and he is alone".
III. Banned
  watch this / look at this / here we go / let's go / one! two! / "Double kill!" as a sentence / insane / unbelievable / the crowd is on its feet (unless there is a crowd) / any slang abbreviation.
IV. Examples (learn the structure, not the words)
  Sheet: 6-12, opponents on match point, our CTs full buy vs an eco of pistols; DJHB on the AWP, kill 1 at 2.0s headshot, kill 2 at 5.5s, dies to an AK at 6.1s, round lost.
  -> ["6-12, match point against them, and they have nothing but pistols. DJHB holds the AWP.", "First one, headshot. Second one down, and it is 2v3.", "But george12's AK finds him from behind. Not enough to hold the map."]
  Sheet: 3-10, our side on an eco with a Five-Seven, opponents on a force; two kills, round won.
  -> ["3-10, eco round, DJHB has a Five-Seven and not much else.", "kyrodis drops, Leem0 next with the headshot, 4v2.", "Pistols beat the force buy and the comeback starts right here."]""",
}

_CATEGORY_LABEL = {
    "zh": {"highlight": "高光", "fail": "下饭（被击杀）", "meme_death": "梗死亡（反复送）", "compilation": "回合合集"},
    "en": {"highlight": "highlight", "fail": "fail (gets killed)", "meme_death": "meme death (repeat feeder)", "compilation": "round compilation"},
}


def select_system_prompt(
    language: str,
    style: str,
    reference_text: str = "",
    *,
    lesson_override: Optional[str] = None,
    system_override: Optional[str] = None,
    keywords: Optional[list[str]] = None,
) -> str:
    """``lesson_override`` / ``system_override`` 来自风格包目录，替换内置的解说课 / 系统提示。
    ``keywords`` 用来从参考字幕里挑和当前局势相近的段落（残局、eco、赛点……），而不是最吵的一段。"""
    lang = "en" if language == "en" else "zh"
    st = style if style in ("hype", "analyst") else "hype"
    base = _SYSTEM_EN if lang == "en" else _SYSTEM_ZH
    if system_override and "{style}" in system_override:
        base = system_override
    try:
        prompt = base.format(style=_STYLE[(lang, st)])
    except (KeyError, IndexError, ValueError):
        prompt = (_SYSTEM_EN if lang == "en" else _SYSTEM_ZH).format(style=_STYLE[(lang, st)])
    prompt += "\n\n" + (lesson_override or _CASTER_LESSON[lang])
    ref = (reference_text or "").strip()
    if ref:
        from .style_reference import reference_excerpt

        excerpt = reference_excerpt(ref, keywords=keywords)
        if lang == "en":
            prompt += (
                "\n\nREFERENCE CAST (transcript excerpts of real commentary, picked for situations like this one; may lack punctuation). "
                "Study how they build tension from the state of the round, how they call a kill and how they land the meaning afterwards, then write in that voice. "
                "Never copy sentences; it contains no facts about the clip you are given.\n<<<\n" + excerpt + "\n>>>"
            )
        else:
            prompt += (
                "\n\n【参考解说（真实解说字幕节选，按与当前局势的相似度挑出来的，可能没有标点）】"
                "学它怎么用局面制造紧张、怎么喊一杀、喊完怎么落到意义上，用这种嗓音来写；不要照抄原句，它不包含你要解说的片段的任何事实。\n<<<\n" + excerpt + "\n>>>"
            )
    return prompt


def _words_budget(budget_chars: int) -> int:
    return max(3, int(budget_chars / EN_CHARS_PER_WORD))


def _slot_screen_note(facts: ClipFacts, slot: CommentarySlot, lang: str, tail_sec: float) -> str:
    """这段窗口里画面在发生什么，让模型知道自己在对着什么说话。"""
    victims = _marker_victims(facts)
    marks = _marker_secs(facts)
    en = lang == "en"

    def kill_ref(i: int) -> str:
        name = victims[i - 1] if 0 < i <= len(victims) and victims[i - 1] else ""
        t = f"{marks[i - 1]:.1f}s" if 0 < i <= len(marks) else ""
        if en:
            return f"kill {i}" + (f" ({name})" if name else "") + (f" at {t}" if t else "")
        return f"第{i}杀" + (f"（{name}）" if name else "") + (f" {t}" if t else "")

    if slot.kind == "open":
        if not marks:
            return "the whole clip; no kill marker, describe the situation and what he is trying" if en else "整段画面，没有击杀点；交代局势和他在干什么"
        return (f"before {kill_ref(1)}; you may keep talking a little past that shot" if en else f"{kill_ref(1)}之前；可以一直说到这一枪响后一点")
    if slot.kind == "call":
        just = ", ".join(kill_ref(i) for i in range(slot.kills_from, slot.kills_to + 1)) if slot.kills_from else ""
        nxt = kill_ref(slot.next_kill) if slot.next_kill else ""
        if en:
            return f"right after {just}" + (f"; {nxt} lands while you speak" if nxt else "")
        return f"{just}刚落地" + (f"；说话期间{nxt}会落地" if nxt else "")
    # payoff
    just = ", ".join(kill_ref(i) for i in range(slot.kills_from, slot.kills_to + 1)) if slot.kills_from else ""
    sit = facts.situation
    bits = []
    if en:
        bits.append(f"after the last kill ({just})" if just else "after the last kill")
        if sit and sit.death_in_clip_sec is not None and sit.death_in_clip_sec >= slot.at_sec - 0.5:
            bits.append(f"he dies at {sit.death_in_clip_sec:.1f}s" + (f" to {sit.death_by}" if sit.death_by else ""))
        bits.append(f"the clip ends at {facts.duration_sec:.1f}s")
        if tail_sec > 0:
            bits.append(f"then freezes on the last frame for up to {tail_sec:.1f}s so you can finish the thought")
        return "; ".join(bits)
    bits.append(f"最后一杀（{just}）之后" if just else "最后一杀之后")
    if sit and sit.death_in_clip_sec is not None and sit.death_in_clip_sec >= slot.at_sec - 0.5:
        bits.append(f"他在 {sit.death_in_clip_sec:.1f} 秒被" + (sit.death_by or "对手") + "击杀")
    bits.append(f"片段在 {facts.duration_sec:.1f} 秒结束")
    if tail_sec > 0:
        bits.append(f"随后最后一帧定格最多 {tail_sec:.1f} 秒，让你把话说完")
    return "；".join(bits)


def build_user_message(facts: ClipFacts, slots: list[CommentarySlot], language: str) -> str:
    lang = "en" if language == "en" else "zh"
    labels = _CATEGORY_LABEL[lang]
    weapon = weapon_display_name((facts.situation.target_weapon if facts.situation and facts.situation.target_weapon else facts.weapon), lang)
    tail_sec = planned_tail_sec(slots, facts.duration_sec)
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
    situation = describe_situation(facts.situation, lang)
    kind_label = {
        "en": {"open": "opening", "call": "kill call", "payoff": "closing"},
        "zh": {"open": "开场", "call": "击杀", "payoff": "收口"},
    }[lang]
    limits = []
    for i, s in enumerate(slots, 1):
        budget = chars_budget(s.window_sec, lang)
        end = s.at_sec + s.window_sec
        note = _slot_screen_note(facts, s, lang, tail_sec)
        if lang == "en":
            limits.append(
                f"segment {i} ({kind_label[s.kind]}): {s.at_sec:.1f}s-{end:.1f}s, about {_words_budget(budget)} words, max {budget} characters. On screen: {note}."
            )
        else:
            limits.append(f"第{i}段（{kind_label[s.kind]}）：{s.at_sec:.1f}–{end:.1f} 秒，不超过 {budget} 字。画面：{note}。")
    if lang == "en":
        return (
            f"Clip: {labels.get(facts.category, facts.category)}, {facts.duration_sec:.1f}s, map {facts.map_name}, round {facts.round if facts.round else 'unknown'}\n"
            f"Our player: {facts.player or 'unknown'}" + (f", holding {weapon}" if weapon else "") + "\n"
            f"Kill count in clip: {facts.kill_count}; victims: {', '.join(facts.victims) or 'none'}"
            + (f"; killed by: {facts.killer_name}" if facts.killer_name else "") + "\n"
            f"Analyzer tags: {', '.join(facts.tags) or 'none'}\n"
            + (f"SITUATION SHEET (the only source of facts):\n{situation}\n" if situation else "SITUATION SHEET: not available, use only the facts above.\n")
            + f"Kill timeline in clip seconds: {'; '.join(kills_desc) or 'n/a'}\n"
            + (f"Existing AI note (reference only): {facts.existing_comment}\n" if facts.existing_comment else "")
            + f"Write {len(slots)} segment(s) as one continuous cast:\n" + "\n".join(limits)
            + "\nReturn JSON: {\"lines\": [...]}"
        )
    return (
        f"片段：{labels.get(facts.category, facts.category)}，{facts.duration_sec:.1f} 秒，地图 {facts.map_name}，第 {facts.round if facts.round else '?'} 回合\n"
        f"本方选手：{facts.player or '未知'}" + (f"，手持 {weapon}" if weapon else "") + "\n"
        f"片段内击杀数：{facts.kill_count}；受害者：{'、'.join(facts.victims) or '无'}"
        + (f"；击杀他的人：{facts.killer_name}" if facts.killer_name else "") + "\n"
        f"分析标签：{'、'.join(facts.tags) or '无'}\n"
        + (f"【局势数据（唯一事实来源）】\n{situation}\n" if situation else "【局势数据】暂无，只能用上面的事实。\n")
        + f"击杀轴（片段秒）：{'；'.join(kills_desc) or '无'}\n"
        + (f"已有 AI 锐评（仅供参考）：{facts.existing_comment}\n" if facts.existing_comment else "")
        + f"请写 {len(slots)} 段，连成一整段解说：\n" + "\n".join(limits)
        + "\n只输出 JSON：{\"lines\": [...]}"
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
        reference_text: str = "",
        lessons: Optional[dict[str, str]] = None,
        system_prompts: Optional[dict[str, str]] = None,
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
        self._reference_text = (reference_text or "").strip()
        self._lessons = dict(lessons or {})
        self._system_prompts = dict(system_prompts or {})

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
                {"role": "system", "content": select_system_prompt(
                    language, self._style, self._reference_text,
                    lesson_override=self._lessons.get("en" if language == "en" else "zh"),
                    system_override=self._system_prompts.get("en" if language == "en" else "zh"),
                    keywords=situation_keywords(facts.situation, facts.tags, facts.kill_count),
                )},
                {"role": "user", "content": build_user_message(facts, slots, language)},
            ],
            "temperature": completion_temperature(self._model, self._base_url, 0.7),
            # 推理型模型会先「想」再写：给足余量，否则正文为空（finish_reason=length）
            "max_tokens": 3000,
        }
        extra_body = dict(completion_extra_body(self._model, self._base_url) or {})
        if "openrouter.ai" in (self._base_url or "").lower() and "reasoning" not in extra_body:
            extra_body["reasoning"] = {"effort": "low"}
        if extra_body:
            create_kwargs["extra_body"] = extra_body
        try:
            resp = await asyncio.wait_for(self._client.chat.completions.create(**create_kwargs), timeout=self._timeout + 5.0)
        except Exception as exc:  # noqa: BLE001 — 任何失败都回退模板
            logger.warning("commentary LLM failed for clip %s: %s", facts.clip_id, exc)
            return None
        choice = resp.choices[0] if getattr(resp, "choices", None) else None
        raw_text = message_text(choice.message if choice else None)
        lines = parse_lines_json(raw_text)
        if not lines:
            logger.warning("commentary LLM returned unparseable output for clip %s: %r", facts.clip_id, (raw_text or "")[:400])
            return None
        return lines


# ─── 组装 ────────────────────────────────────────────────────────────────────

def facts_from_row(
    row: dict[str, Any],
    *,
    duration_sec: Optional[float] = None,
    match_result: Optional[dict[str, Any]] = None,
) -> ClipFacts:
    """从 recorded_clips 行（clip_meta 已展平）提取解说需要的事实；
    给了该 demo 的解析结果 ``match_result`` 就顺便把局势（比分、经济、存活……）挖出来。"""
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
    situation: Optional[Situation] = None
    if match_result:
        try:
            from .situation import build_situation

            situation = build_situation(match_result, {**row, "duration_sec": dur})
        except Exception as exc:  # noqa: BLE001 — 局势是加分项，挖不出来不影响出词
            logger.warning("commentary situation extraction failed clip=%s: %s", row.get("id"), exc)
            situation = None
    return ClipFacts(
        clip_id=int(row.get("id") or 0),
        duration_sec=float(dur or 0.0),
        category=str(row.get("category") or "highlight"),
        map_name=str(row.get("map_name") or "unknown"),
        round=rnd,
        player=player,
        weapon=str(row.get("weapon_used") or (situation.target_weapon if situation else "") or ""),
        kill_count=kills,
        victims=[str(v) for v in victims],
        killer_name=(str(row["killer_name"]) if row.get("killer_name") else None),
        tags=[str(t) for t in tags],
        kill_markers=[m for m in markers if isinstance(m, dict)],
        existing_comment=(str(row["ai_commentary"]) if row.get("ai_commentary") else None),
        demo_path=str(row.get("demo_path") or ""),
        situation=situation,
    )


async def build_script(
    facts: ClipFacts,
    language: str,
    writer: Optional[CommentaryScriptWriter] = None,
    override_texts: Optional[list[str]] = None,
    *,
    tail_max_sec: float = 0.0,
) -> CommentaryScript:
    """规划口播位并产出文本。``override_texts`` 是用户在预览面板里改过的词：
    按槽位顺序一一对应，空字符串表示这一句不说；给了覆盖就不再调 LLM。
    ``tail_max_sec`` 允许收口句把片尾定格延长这么多秒。"""
    lang = "en" if language == "en" else "zh"
    slots = plan_slots(facts, tail_max_sec)
    if not slots:
        return CommentaryScript(language=lang, lines=[], source="template")
    tail = planned_tail_sec(slots, facts.duration_sec)
    texts: Optional[list[str]] = None
    source = "template"
    if override_texts is not None and any(str(t or "").strip() for t in override_texts):
        texts = [str(t or "") for t in override_texts][: len(slots)]
        texts += [""] * (len(slots) - len(texts))
        source = "manual"
    elif writer is not None:
        texts = await writer.write(facts, slots, lang)
        if texts:
            source = "llm"
    if not texts:
        texts = template_lines(facts, slots, lang)
    lines: list[CommentaryLine] = []
    for slot, text in zip(slots, texts):
        if source == "manual":
            # 用户亲手改过的词不再按预算裁剪：预览面板已把字数上限摆在旁边，超长由 TTS 加速兜底
            fitted = re.sub(r"\s+", " ", str(text or "").strip())[:300]
        else:
            fitted = fit_text(text, fit_limit(chars_budget(slot.window_sec, lang)), lang)
            # 模型偶尔用逗号收尾（"3比10，一把57，"）：TTS 会读成悬着的半句，补成句号
            if fitted and fitted[-1] in "，、；,;":
                fitted = fitted[:-1].rstrip() + ("。" if lang == "zh" else ".")
        if fitted:
            lines.append(CommentaryLine(kind=slot.kind, text=fitted, at_sec=slot.at_sec, window_sec=slot.window_sec))
    return CommentaryScript(language=lang, lines=lines, source=source, tail_sec=tail if lines else 0.0)
