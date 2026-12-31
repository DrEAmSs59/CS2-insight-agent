"""局势事实：从已存的 demo 解析结果（match_results.result_json）里，为一段录制片段挖出
解说真正需要的东西——比分、阵营、经济、炸弹、时钟、存活人数、每一杀的细节、选手之后的死亡。

数据来源（都在 result_json 里，不用重新解析 demo）：
    analysis_workspace.rounds[n]   阵营 / 回合前比分 / 装备价值与经济类型 / 包点 / 结束原因 / 全场击杀与下包事件
    analysis_workspace.players     选手 → 队伍 key
    players["steamid:<目标>"]      目标选手视角：clips（score_own/opp、round_won、weapon_used）与 round_timeline（含爆头、穿烟等修饰）
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger(__name__)

ROUND_TIME_SEC = 115
BOMB_TIME_SEC = 40
MR = 12  # MR12：先到 13


@dataclass
class KillDetail:
    video_sec: Optional[float]
    victim: str
    weapon: str = ""
    headshot: bool = False
    clock: str = ""            # 回合时钟 "00:23"
    seconds_left: Optional[int] = None
    alive_own: Optional[int] = None   # 这一杀之前
    alive_opp: Optional[int] = None
    flags: list[str] = field(default_factory=list)  # through_smoke / wallbang / noscope / blind / flash_assist / trade / first_kill


@dataclass
class Situation:
    side: str = ""                      # "T" / "CT"
    score_own: Optional[int] = None     # 回合开始前
    score_opp: Optional[int] = None
    economy_own: str = ""               # full / force / eco / pistol …
    economy_opp: str = ""
    equip_own: Optional[int] = None
    equip_opp: Optional[int] = None
    round_won: Optional[bool] = None
    end_reason: str = ""
    site: str = ""
    bomb_planted_clock: str = ""        # 下包时钟（如果这回合下了包）
    bomb_planted_before_last_kill: bool = False
    bomb_defused: bool = False
    kills: list[KillDetail] = field(default_factory=list)
    death_in_clip_sec: Optional[float] = None
    death_by: str = ""
    death_weapon: str = ""
    death_clock: str = ""
    teammates_alive_at_end: Optional[int] = None
    enemies_alive_at_end: Optional[int] = None
    pistol_round: bool = False
    match_point_own: bool = False
    match_point_opp: bool = False
    half: int = 0
    target_weapon: str = ""

    @property
    def clutch_vs(self) -> Optional[int]:
        """最后一杀之前若只剩自己一人且对面≥1，返回对面人数。"""
        if not self.kills:
            return None
        k = self.kills[-1]
        if k.alive_own == 1 and (k.alive_opp or 0) >= 1:
            return int(k.alive_opp or 0)
        return None


def _int(v: Any, default: Optional[int] = None) -> Optional[int]:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _clock_to_sec(text: str) -> Optional[int]:
    try:
        m, s = str(text).split(":")
        return int(m) * 60 + int(s)
    except (ValueError, AttributeError):
        return None


def _seconds_left(clock: str, bomb_clock: str) -> Optional[int]:
    t = _clock_to_sec(clock)
    if t is None:
        return None
    b = _clock_to_sec(bomb_clock) if bomb_clock else None
    if b is not None and t >= b:
        return max(0, BOMB_TIME_SEC - (t - b))
    return max(0, ROUND_TIME_SEC - t)


def _economy_label(raw: Any, equip: Optional[int], pistol: bool) -> str:
    s = str(raw or "").strip().lower()
    if pistol:
        return "pistol"
    if s:
        return s
    if equip is None:
        return ""
    if equip < 6000:
        return "eco"
    if equip < 17000:
        return "force"
    return "full"


def build_situation(result: dict[str, Any], row: dict[str, Any]) -> Optional[Situation]:
    """纯函数：给解析结果 JSON 与 recorded_clips 行，组局势。缺数据就尽量少填，不抛。"""
    if not isinstance(result, dict):
        return None
    aw = result.get("analysis_workspace") if isinstance(result.get("analysis_workspace"), dict) else {}
    if not aw and not isinstance(result.get("players"), dict):
        return None
    rnd = _int(row.get("round"))
    if not rnd:
        return None
    sid = str(row.get("target_steam_id") or row.get("steamid") or "").strip()
    name = str(row.get("target_player") or row.get("player_name") or "").strip()
    tick_rate = float(aw.get("tick_rate") or 64.0) or 64.0

    players = aw.get("players") if isinstance(aw.get("players"), list) else []
    team_by_name: dict[str, str] = {}
    team_by_sid: dict[str, str] = {}
    team_sizes: dict[str, int] = {}
    for p in players:
        if not isinstance(p, dict):
            continue
        tk = str(p.get("team_key") or "")
        if not tk:
            continue
        team_by_name[str(p.get("name") or "")] = tk
        team_by_sid[str(p.get("steam_id64") or "")] = tk
        team_sizes[tk] = team_sizes.get(tk, 0) + 1
    own_team = team_by_sid.get(sid) or team_by_name.get(name) or ""
    opp_team = {"a": "b", "b": "a"}.get(own_team, "")

    rd: dict[str, Any] = {}
    for r in aw.get("rounds") or []:
        if isinstance(r, dict) and _int(r.get("round_number")) == rnd:
            rd = r
            break

    sit = Situation()
    sit.pistol_round = rnd in (1, MR + 1)
    sit.half = 1 if rnd <= MR else 2
    if rd and own_team:
        sit.side = str(rd.get(f"team_{own_team}_side") or "")
        sit.score_own = _int(rd.get(f"team_{own_team}_score_before"))
        sit.score_opp = _int(rd.get(f"team_{opp_team}_score_before"))
        sit.equip_own = _int(rd.get(f"team_{own_team}_equipment_value"))
        sit.equip_opp = _int(rd.get(f"team_{opp_team}_equipment_value"))
        sit.economy_own = _economy_label(rd.get(f"team_{own_team}_economy"), sit.equip_own, sit.pistol_round)
        sit.economy_opp = _economy_label(rd.get(f"team_{opp_team}_economy"), sit.equip_opp, sit.pistol_round)
        winner = str(rd.get("winner_team_key") or "")
        if winner in ("a", "b"):
            sit.round_won = winner == own_team
        sit.end_reason = str(rd.get("end_reason") or "")
        sit.site = str(rd.get("site") or "")
    if sit.score_own is not None and sit.score_opp is not None:
        sit.match_point_own = sit.score_own == MR
        sit.match_point_opp = sit.score_opp == MR

    # 目标选手视角的 clip（比分/胜负兜底、武器）
    target_entry = (result.get("players") or {}).get(f"steamid:{sid}") if isinstance(result.get("players"), dict) else None
    row_kill_ticks = [t for t in (_int(x) for x in (row.get("kill_ticks") or [])) if t is not None]
    if isinstance(target_entry, dict):
        for c in target_entry.get("clips") or []:
            if not isinstance(c, dict) or _int(c.get("round")) != rnd:
                continue
            ct = [t for t in (_int(x) for x in (c.get("kill_ticks") or [])) if t is not None]
            if row_kill_ticks and ct and not (set(ct) & set(row_kill_ticks)):
                continue
            if sit.score_own is None:
                sit.score_own, sit.score_opp = _int(c.get("score_own")), _int(c.get("score_opp"))
            if sit.round_won is None and c.get("round_won") is not None:
                sit.round_won = bool(c.get("round_won"))
            sit.target_weapon = str(c.get("weapon_used") or "")
            break

    # 片段时间轴：tick → 片段秒
    seg_start = None
    for s in row.get("planned_segments") or []:
        if isinstance(s, dict) and s.get("demo_start_tick") is not None:
            seg_start = _int(s.get("demo_start_tick"))
            break
    marker_sec_by_tick: dict[int, float] = {}
    for m in row.get("kill_markers") or []:
        if isinstance(m, dict) and m.get("tick") is not None and m.get("video_sec") is not None:
            try:
                marker_sec_by_tick[int(m["tick"])] = float(m["video_sec"])
            except (TypeError, ValueError):
                pass
    try:
        clip_dur = float(row.get("duration_sec") or 0.0)
    except (TypeError, ValueError):
        clip_dur = 0.0

    def tick_to_sec(tick: Optional[int]) -> Optional[float]:
        if tick is None:
            return None
        if tick in marker_sec_by_tick:
            return marker_sec_by_tick[tick]
        if seg_start is None:
            return None
        sec = (tick - seg_start) / tick_rate
        if sec < -0.5 or (clip_dur and sec > clip_dur + 0.5):
            return None
        return round(max(0.0, sec), 3)

    # 全场事件：击杀（算存活）、下包、拆包
    events = rd.get("events") if isinstance(rd.get("events"), list) else []
    kills_all = sorted(
        (e for e in events if isinstance(e, dict) and e.get("type") == "kill" and e.get("tick") is not None),
        key=lambda e: _int(e.get("tick")) or 0,
    )
    plant = next((e for e in events if isinstance(e, dict) and e.get("type") == "plant"), None)
    defuse = next((e for e in events if isinstance(e, dict) and e.get("type") in ("defuse", "bomb_defused")), None)
    if plant:
        sit.bomb_planted_clock = str(plant.get("time_text") or "")
        if plant.get("site") and not sit.site:
            sit.site = str(plant.get("site"))
    sit.bomb_defused = bool(defuse) or sit.end_reason == "bomb_defused"

    # 目标视角的击杀修饰（爆头/穿烟/穿墙/盲/闪助/补枪/首杀）
    mods_by_tick: dict[int, dict[str, Any]] = {}
    death_ev: Optional[dict[str, Any]] = None
    if isinstance(target_entry, dict):
        for rt in target_entry.get("round_timeline") or []:
            if not isinstance(rt, dict) or _int(rt.get("round_number")) != rnd:
                continue
            for e in rt.get("events") or []:
                if not isinstance(e, dict):
                    continue
                if e.get("type") == "kill" and e.get("tick") is not None:
                    mods_by_tick[int(e["tick"])] = e
                elif e.get("type") == "death" and death_ev is None:
                    death_ev = e
            break

    own_size = team_sizes.get(own_team, 5) or 5
    opp_size = team_sizes.get(opp_team, 5) or 5
    dead_own = dead_opp = 0
    target_kill_ticks = set(row_kill_ticks) or set(marker_sec_by_tick)
    for e in kills_all:
        tick = _int(e.get("tick")) or 0
        actor = str(e.get("actor") or "")
        victim = str(e.get("target") or "")
        if tick in target_kill_ticks or (actor == name and victim):
            plant_before = bool(plant and _int(plant.get("tick")) is not None and _int(plant.get("tick")) <= tick)
            mods = mods_by_tick.get(tick, {})
            m = mods.get("modifiers") if isinstance(mods.get("modifiers"), dict) else {}
            flags = []
            for key, label in (("through_smoke", "through_smoke"), ("through_wall", "wallbang"), ("no_scope", "noscope"),
                               ("attacker_blind", "blind"), ("flash_assisted", "flash_assist"), ("trade_kill", "trade"),
                               ("first_kill", "first_kill"), ("airborne", "jump")):
                if m.get(key) or mods.get(f"is_{key}"):
                    flags.append(label)
            clock = str(e.get("time_text") or mods.get("time_text") or "")
            sit.kills.append(KillDetail(
                video_sec=tick_to_sec(tick),
                victim=victim or str(mods.get("victim_name") or ""),
                weapon=str(mods.get("weapon_name") or e.get("weapon") or ""),
                headshot=bool(e.get("headshot") or mods.get("is_headshot")),
                clock=clock,
                seconds_left=_seconds_left(clock, sit.bomb_planted_clock if plant_before else ""),
                alive_own=max(0, own_size - dead_own),
                alive_opp=max(0, opp_size - dead_opp),
                flags=flags,
            ))
            if plant_before:
                sit.bomb_planted_before_last_kill = True
        vt = team_by_name.get(victim, "")
        if vt == own_team:
            dead_own += 1
        elif vt == opp_team:
            dead_opp += 1
        if sit.kills and tick == max(target_kill_ticks or {0}):
            sit.teammates_alive_at_end = max(0, own_size - dead_own)
            sit.enemies_alive_at_end = max(0, opp_size - dead_opp)

    if death_ev:
        dt = _int(death_ev.get("tick"))
        sit.death_in_clip_sec = tick_to_sec(dt)
        sit.death_by = str(death_ev.get("attacker_name") or "")
        sit.death_weapon = str(death_ev.get("weapon_name") or "")
        sit.death_clock = str(death_ev.get("time_text") or "")
    if not sit.target_weapon and sit.kills:
        sit.target_weapon = sit.kills[-1].weapon
    return sit


def describe_situation(sit: Optional[Situation], lang: str) -> str:
    """给大模型的「局势」段。只写有数据的行。"""
    if sit is None:
        return ""
    en = lang == "en"
    out: list[str] = []
    if sit.score_own is not None and sit.score_opp is not None:
        s = f"{sit.score_own}-{sit.score_opp}"
        extra = ""
        if sit.match_point_opp:
            extra = " (opponents on match point)" if en else "（对手赛点）"
        elif sit.match_point_own:
            extra = " (our player's team on match point)" if en else "（本方赛点）"
        out.append((f"Score before the round (our player's team first): {s}{extra}" if en else f"回合开始前比分（本方在前）：{s}{extra}"))
    if sit.side:
        out.append((f"Side: {sit.side}" + (", pistol round" if sit.pistol_round else "")) if en else (f"阵营：{sit.side}" + ("，手枪局" if sit.pistol_round else "")))
    if sit.economy_own or sit.economy_opp:
        eo = sit.economy_own or "?"
        ep = sit.economy_opp or "?"
        if en:
            out.append(f"Economy: our player's team {eo}" + (f" (${sit.equip_own})" if sit.equip_own else "") + f" vs opponents {ep}" + (f" (${sit.equip_opp})" if sit.equip_opp else ""))
        else:
            out.append(f"经济：本方 {eo}" + (f"（${sit.equip_own}）" if sit.equip_own else "") + f"，对方 {ep}" + (f"（${sit.equip_opp}）" if sit.equip_opp else ""))
    if sit.bomb_planted_clock:
        where = f" on {sit.site}" if sit.site else ""
        out.append((f"Bomb planted at {sit.bomb_planted_clock}{where}" + (" — the bomb is down during the kills" if sit.bomb_planted_before_last_kill else " (after the kills shown)")) if en
                   else (f"下包时间 {sit.bomb_planted_clock}" + (f"，{sit.site} 点" if sit.site else "") + ("，击杀发生时包已下" if sit.bomb_planted_before_last_kill else "（在片段击杀之后才下包）")))
    elif sit.site:
        out.append(f"Site: {sit.site}" if en else f"包点：{sit.site}")
    for i, k in enumerate(sit.kills, 1):
        bits = []
        if k.video_sec is not None:
            bits.append(f"{k.video_sec:.1f}s")
        bits.append((f"kills {k.victim}" if en else f"击杀 {k.victim}") if k.victim else ("kill" if en else "击杀"))
        if k.weapon:
            bits.append(f"with {k.weapon}" if en else f"用 {k.weapon}")
        if k.headshot:
            bits.append("headshot" if en else "爆头")
        if k.flags:
            bits.append(", ".join(k.flags))
        if k.clock:
            left = f", ~{k.seconds_left}s left" if k.seconds_left is not None else ""
            bits.append((f"clock {k.clock}{left}") if en else (f"时钟 {k.clock}" + (f"，约剩 {k.seconds_left} 秒" if k.seconds_left is not None else "")))
        if k.alive_own is not None and k.alive_opp is not None:
            bits.append((f"{k.alive_own}v{k.alive_opp} before this kill") if en else f"这一杀前 {k.alive_own}v{k.alive_opp}")
        out.append((f"Kill {i}: " if en else f"第{i}杀：") + ("; ".join(bits) if en else "，".join(bits)))
    cv = sit.clutch_vs
    if cv:
        out.append((f"CLUTCH: our player is the last one alive against {cv}") if en else f"残局：本方只剩他一人，对面 {cv} 人")
    if sit.teammates_alive_at_end is not None and sit.enemies_alive_at_end is not None:
        out.append((f"After the last kill: {sit.teammates_alive_at_end}v{sit.enemies_alive_at_end}") if en else f"最后一杀后：{sit.teammates_alive_at_end}v{sit.enemies_alive_at_end}")
    if sit.death_in_clip_sec is not None:
        out.append((f"Our player dies at {sit.death_in_clip_sec:.1f}s" + (f" to {sit.death_by}" if sit.death_by else "") + (f" ({sit.death_weapon})" if sit.death_weapon else "")) if en
                   else (f"他在 {sit.death_in_clip_sec:.1f} 秒被" + (sit.death_by or "对手") + (f"（{sit.death_weapon}）" if sit.death_weapon else "") + "击杀"))
    elif sit.death_clock:
        out.append((f"Our player dies later in the round (clock {sit.death_clock}" + (f", by {sit.death_by}" if sit.death_by else "") + ")") if en
                   else (f"他在片段之后的 {sit.death_clock} 被" + (sit.death_by or "对手") + "击杀"))
    if sit.round_won is not None:
        if en:
            reason = {"ct_killed": "CTs eliminated", "t_killed": "Ts eliminated", "bomb_defused": "bomb defused", "bomb_exploded": "bomb exploded", "target_bombed": "bomb exploded", "time": "time ran out"}.get(sit.end_reason, sit.end_reason)
            out.append(f"Round result: {'WON' if sit.round_won else 'LOST'}" + (f" ({reason})" if reason else ""))
        else:
            reason = {"ct_killed": "CT 被全灭", "t_killed": "T 被全灭", "bomb_defused": "拆包成功", "bomb_exploded": "炸弹爆炸", "target_bombed": "炸弹爆炸", "time": "时间耗尽"}.get(sit.end_reason, sit.end_reason)
            out.append(f"回合结果：{'赢' if sit.round_won else '输'}" + (f"（{reason}）" if reason else ""))
    return "\n".join(out)


def situation_keywords(sit: Optional[Situation], tags: list[str], kill_count: int) -> list[str]:
    """给语料检索用的关键词（英文，语料多为英文字幕）。"""
    kws: list[str] = []
    if kill_count >= 5:
        kws += ["ace", "all five"]
    elif kill_count == 4:
        kws += ["quad", "4k"]
    elif kill_count == 3:
        kws += ["triple", "third kill"]
    elif kill_count == 2:
        kws += ["double", "second kill", "two down"]
    if sit:
        if sit.clutch_vs:
            kws += ["clutch", "alone", "1v", "last man", "on his own"]
        if sit.economy_own in ("eco", "pistol", "force") and sit.economy_opp == "full":
            kws += ["pistol", "eco", "nothing but", "deagle", "p250", "five seven", "force buy"]
        if sit.bomb_planted_before_last_kill:
            kws += ["bomb is down", "planted", "seconds left", "defuse", "ten seconds"]
        if sit.match_point_opp or sit.match_point_own:
            kws += ["match point", "championship", "map point", "series"]
        if "AWP" in (sit.target_weapon or "").upper():
            kws += ["awp", "scoped", "one shot", "big green"]
        if any("knife" in (k.weapon or "").lower() for k in sit.kills):
            kws += ["knife"]
        if any("through_smoke" in k.flags or "wallbang" in k.flags for k in sit.kills):
            kws += ["smoke", "wall", "spam"]
        if sit.round_won is False:
            kws += ["not enough", "so close", "can't save"]
    tag_text = " ".join(tags)
    if "残血" in tag_text or "锁血" in tag_text or "1hp" in tag_text.lower():
        kws += ["hp", "health", "burning", "one hp"]
    return kws


async def load_match_results(rows) -> dict[str, dict[str, Any]]:
    """按 demo_path 取每个片段对应 demo 的最新解析结果（match_results.result_json）。
    没有 demo_path 的行、没解析过的 demo、数据库不可用：都静默跳过——局势是加分项。"""
    paths: set[str] = set()
    for r in rows or []:
        if isinstance(r, dict):
            p = str(r.get("demo_path") or "").strip()
            if p:
                paths.add(p)
    if not paths:
        return {}
    try:
        from ..databases import demo_db
    except Exception as exc:  # noqa: BLE001
        logger.warning("commentary: demo db unavailable: %s", exc)
        return {}
    out: dict[str, dict[str, Any]] = {}
    for p in sorted(paths):
        try:
            res = await demo_db.get_result(p)
            if not isinstance(res, dict):
                # 录制器录的是 demo 的缓存副本（demo-cache/demo_<hash>.dem），解析结果却挂在原始路径上：
                # 经 demo_files.cached_path 找回原路径，再退一步按文件名匹配
                res = await _result_via_cached_path(demo_db, p)
        except Exception as exc:  # noqa: BLE001
            logger.warning("commentary: load match result failed for %s: %s", p, exc)
            continue
        if isinstance(res, dict):
            out[p] = res
    return out


async def _result_via_cached_path(demo_db: Any, cached: str) -> Optional[dict[str, Any]]:
    import json
    import os

    import aiosqlite

    async with aiosqlite.connect(str(demo_db.db_path)) as conn:
        row = await (await conn.execute(
            "SELECT path FROM demo_files WHERE cached_path = ? ORDER BY id DESC LIMIT 1", (cached,),
        )).fetchone()
        original = str(row[0]) if row and row[0] else ""
        if original:
            hit = await (await conn.execute(
                "SELECT result_json FROM match_results WHERE demo_path = ? ORDER BY id DESC LIMIT 1", (original,),
            )).fetchone()
            if hit and hit[0]:
                return json.loads(hit[0])
        name = os.path.basename(cached)
        if name:
            hit = await (await conn.execute(
                "SELECT result_json FROM match_results WHERE demo_path LIKE ? ORDER BY id DESC LIMIT 1", ("%" + name,),
            )).fetchone()
            if hit and hit[0]:
                return json.loads(hit[0])
    return None
