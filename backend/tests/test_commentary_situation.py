import asyncio

from app.commentary.situation import build_situation, describe_situation, load_match_results, situation_keywords


def _result():
    return {
        "analysis_workspace": {
            "tick_rate": 64,
            "players": [
                {"name": "Kenny", "team_key": "a", "steam_id64": "1"},
                {"name": "mate", "team_key": "a", "steam_id64": "2"},
                {"name": "enemy1", "team_key": "b", "steam_id64": "3"},
                {"name": "enemy2", "team_key": "b", "steam_id64": "4"},
                {"name": "enemy3", "team_key": "b", "steam_id64": "5"},
            ],
            "rounds": [{
                "round_number": 19, "team_a_side": "CT", "team_b_side": "T",
                "team_a_score_before": 6, "team_b_score_before": 12,
                "team_a_equipment_value": 28150, "team_b_equipment_value": 3700,
                "team_a_economy": "full", "team_b_economy": "eco",
                "winner_team_key": "b", "end_reason": "ct_killed", "site": "B",
                "events": [
                    {"type": "kill", "tick": 1000, "actor": "enemy1", "target": "mate", "weapon": "tec9", "headshot": False, "time_text": "00:10"},
                    {"type": "kill", "tick": 1128, "actor": "Kenny", "target": "enemy1", "weapon": "awp", "headshot": True, "time_text": "00:12"},
                    {"type": "kill", "tick": 1320, "actor": "Kenny", "target": "enemy2", "weapon": "awp", "headshot": False, "time_text": "00:15"},
                    {"type": "plant", "tick": 1400, "actor": "enemy3", "site": "B", "time_text": "00:16"},
                    {"type": "kill", "tick": 1500, "actor": "enemy3", "target": "Kenny", "weapon": "ak47", "headshot": False, "time_text": "00:18"},
                ],
            }],
        },
        "players": {
            "steamid:1": {
                "clips": [{"round": 19, "kill_ticks": [1128, 1320], "score_own": 6, "score_opp": 12, "round_won": False, "weapon_used": "AWP"}],
                "round_timeline": [{
                    "round_number": 19,
                    "events": [
                        {"type": "kill", "tick": 1128, "victim_name": "enemy1", "weapon_name": "AWP", "is_headshot": True, "time_text": "00:12",
                         "modifiers": {"first_kill": False, "through_smoke": True}},
                        {"type": "kill", "tick": 1320, "victim_name": "enemy2", "weapon_name": "AWP", "time_text": "00:15", "modifiers": {}},
                        {"type": "death", "tick": 1500, "attacker_name": "enemy3", "weapon_name": "AK-47", "time_text": "00:18"},
                    ],
                }],
            }
        },
    }


def _row():
    return {
        "id": 5, "round": 19, "target_steam_id": "1", "player_name": "Kenny", "duration_sec": 8.0,
        "kill_ticks": [1128, 1320],
        "kill_markers": [{"tick": 1128, "video_sec": 2.0, "victim": "enemy1"}, {"tick": 1320, "video_sec": 5.0, "victim": "enemy2"}],
        "planned_segments": [{"demo_start_tick": 1000, "demo_end_tick": 1512}],
    }


def test_build_situation_reads_score_side_economy_and_result():
    sit = build_situation(_result(), _row())
    assert sit is not None
    assert (sit.side, sit.score_own, sit.score_opp) == ("CT", 6, 12)
    assert sit.match_point_opp and not sit.match_point_own
    assert (sit.economy_own, sit.economy_opp) == ("full", "eco")
    assert sit.round_won is False and sit.end_reason == "ct_killed"
    assert sit.site == "B" and sit.bomb_planted_clock == "00:16"
    assert sit.bomb_planted_before_last_kill is False
    assert sit.target_weapon == "AWP"


def test_build_situation_kill_details_alive_counts_and_death():
    sit = build_situation(_result(), _row())
    assert [k.victim for k in sit.kills] == ["enemy1", "enemy2"]
    k1, k2 = sit.kills
    assert k1.video_sec == 2.0 and k1.headshot and "through_smoke" in k1.flags
    assert (k1.alive_own, k1.alive_opp) == (1, 3)   # 队友先倒，开枪前 1v3
    assert (k2.alive_own, k2.alive_opp) == (1, 2)
    assert k1.seconds_left == 115 - 12
    assert sit.clutch_vs == 2
    assert (sit.teammates_alive_at_end, sit.enemies_alive_at_end) == (1, 1)
    # 死亡 tick 1500 → (1500-1000)/64 = 7.8s，在片段内
    assert sit.death_in_clip_sec == 7.812 and sit.death_by == "enemy3" and sit.death_weapon == "AK-47"


def test_describe_situation_both_languages():
    sit = build_situation(_result(), _row())
    en = describe_situation(sit, "en")
    zh = describe_situation(sit, "zh")
    assert "6-12" in en and "match point" in en and "CLUTCH" in en and "Round result: LOST" in en
    assert "6-12" in zh and "赛点" in zh and "残局" in zh and "回合结果：输" in zh
    assert "through_smoke" in en
    assert describe_situation(None, "en") == ""


def test_situation_keywords_follow_the_state():
    sit = build_situation(_result(), _row())
    kws = situation_keywords(sit, ["残血"], 2)
    assert "clutch" in kws and "awp" in kws and "match point" in kws and "double" in kws and "hp" in kws
    assert "two" not in kws  # 泛词不进检索


def test_build_situation_returns_none_without_round_or_result():
    assert build_situation({}, _row()) is None
    assert build_situation(_result(), {"id": 1}) is None


def test_load_match_results_skips_rows_without_demo_path():
    assert asyncio.run(load_match_results([{"id": 1}, None, {"demo_path": ""}])) == {}
