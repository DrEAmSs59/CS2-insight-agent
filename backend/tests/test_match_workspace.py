from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal

import pytest

from app import native_table as pd

from app.features.demo_analysis.match_workspace import (
    MATCH_WORKSPACE_ALGORITHM_VERSION,
    _build_round_windows,
    _enrich_grenade_events,
    _extract_grenade_trajectories,
    _player_stats,
    _round_headline,
    build_match_workspace,
)


def test_final_round_window_keeps_visible_result_tail_until_demo_end():
    windows = _build_round_windows(
        round_freeze_end_ticks={1: 100},
        round_freeze_start_ticks={1: 50},
        round_end_tick_map={1: 500},
        re_df=pd.DataFrame(),
        match_start_tick=1,
        tick_rate=64,
        demo_end_tick=620,
    )

    assert windows[0]["round_end_tick"] == 500
    assert windows[0]["end_tick"] == 620
    assert windows[0]["record_end_tick"] == 620


@dataclass
class _SharedFacts:
    round_end_tick_map: dict[int, int]
    match_summary: tuple[int, int, str, int, str, str]
    demo_max_tick: int

    def roster_snapshot(self):
        return [
            {"name": "Alpha", "steamid64": "1", "team_num": 2},
            {"name": "Bravo", "steamid64": "2", "team_num": 3},
        ]


class _Parser:
    def parse_grenades(self, *, grenades):
        assert grenades is False
        return pd.DataFrame([
            {"grenade_type": "CSmokeGrenadeProjectile", "grenade_entity_id": 7, "tick": 160, "x": 100.0, "y": 200.0, "z": 20.0, "steamid": "1", "name": "Alpha"},
            {"grenade_type": "CSmokeGrenadeProjectile", "grenade_entity_id": 7, "tick": 170, "x": 150.0, "y": 250.0, "z": 30.0, "steamid": "1", "name": "Alpha"},
            {"grenade_type": "CSmokeGrenadeProjectile", "grenade_entity_id": 7, "tick": 179, "x": 210.0, "y": 310.0, "z": 10.0, "steamid": "1", "name": "Alpha"},
        ])


class _SmokeWithStationaryTailParser:
    def parse_grenades(self, *, grenades):
        return pd.DataFrame([
            {"grenade_type": "CSmokeGrenadeProjectile", "grenade_entity_id": 9, "tick": 100, "x": 0.0, "y": 0.0, "steamid": "1", "name": "Alpha"},
            {"grenade_type": "CSmokeGrenadeProjectile", "grenade_entity_id": 9, "tick": 110, "x": 100.0, "y": 50.0, "steamid": "1", "name": "Alpha"},
            {"grenade_type": "CSmokeGrenadeProjectile", "grenade_entity_id": 9, "tick": 120, "x": 180.0, "y": 90.0, "steamid": "1", "name": "Alpha"},
            {"grenade_type": "CSmokeGrenadeProjectile", "grenade_entity_id": 9, "tick": 130, "x": 180.0, "y": 90.0, "steamid": "1", "name": "Alpha"},
            {"grenade_type": "CSmokeGrenadeProjectile", "grenade_entity_id": 9, "tick": 160, "x": 180.0, "y": 90.0, "steamid": "1", "name": "Alpha"},
        ])


def test_native_trajectories_use_filtered_samples_and_legacy_rounding():
    class NativeParser:
        def parse_grenade_trajectories(self, classes, gap):
            assert gap == 80
            assert "CSmokeGrenadeProjectile" in classes
            return [("CSmokeGrenadeProjectile", " Alpha ", 1, [
                (160, 1.125, 2.375, None), (179, -0.875, 11.0, 1.125),
            ])]

    assert _extract_grenade_trajectories(NativeParser(), 64) == [{
        "kind": "烟雾弹", "actor": "Alpha", "steamid64": "1",
        "throw_tick": 160, "end_tick": 179,
        "points": [{"tick": 160, "x": 1.12, "y": 2.38},
                   {"tick": 179, "x": -0.88, "y": 11.0, "z": 1.12}],
    }]


def test_native_trajectory_parse_failure_is_reported_without_reparsing(caplog):
    class BrokenParser:
        def parse_grenade_trajectories(self, classes, gap):
            raise ValueError("Damaged demo")

        def parse_grenades(self, *, grenades):
            pytest.fail("A second parse would repeat the failure")

    assert _extract_grenade_trajectories(BrokenParser(), 64) == []
    assert "Damaged demo" in caplog.text


def test_smoke_trajectory_discards_stationary_effect_tail():
    trajectories = _extract_grenade_trajectories(_SmokeWithStationaryTailParser(), 64)

    assert len(trajectories) == 1
    assert trajectories[0]["throw_tick"] == 100
    assert trajectories[0]["end_tick"] == 130
    assert [point["tick"] for point in trajectories[0]["points"]] == [100, 110, 120, 130]


def test_grenade_trajectories_keep_stable_ticks_reuse_gaps_and_numeric_coercion():
    base = {
        "grenade_type": "CHEGrenadeProjectile",
        "grenade_entity_id": 2,
        "name": "Alpha",
        "steamid": "1",
        "y": 2,
    }
    frame = pd.DataFrame([
        {**base, "tick": 90, "x": 9},
        {**base, "tick": "10", "x": "1.125", "z": "bad"},
        {**base, "tick": 10, "x": 2, "name": "Later same tick"},
        {**base, "tick": 171, "x": 17, "name": "Reused"},
        {**base, "tick": "bad", "x": 99},
        {**base, "tick": 11, "x": "bad"},
        {**base, "tick": 12, "x": 1, "y": None},
        {**base, "tick": 5, "x": 1, "grenade_type": "CInferno"},
        {
            "grenade_type": "CMolotovProjectile", "grenade_entity_id": "3",
            "tick": "40", "x": "4", "y": "5", "z": "6.125",
            "name": "Molotov", "steamid": 42,
        },
        {"grenade_type": "CFlashbangProjectile", "grenade_entity_id": None, "tick": 30, "x": 3, "y": 3},
        {"grenade_type": "CFlashbangProjectile", "grenade_entity_id": None, "tick": 20, "x": 2, "y": 3},
    ])

    class Parser:
        def parse_grenades(self, *, grenades):
            return frame

    trajectories = _extract_grenade_trajectories(Parser(), 64)

    assert [
        (row["kind"], row["actor"], row["steamid64"], row["throw_tick"], row["end_tick"])
        for row in trajectories
    ] == [
        ("HE 手雷", "Alpha", "1", 10, 90),
        ("HE 手雷", "Reused", "1", 171, 171),
        ("燃烧弹", "Molotov", "42", 40, 40),
        ("闪光弹", "", "", 20, 30),
    ]
    assert [row["points"] for row in trajectories] == [
        [{"tick": 10, "x": 1.12, "y": 2.0}, {"tick": 10, "x": 2.0, "y": 2.0}, {"tick": 90, "x": 9.0, "y": 2.0}],
        [{"tick": 171, "x": 17.0, "y": 2.0}],
        [{"tick": 40, "x": 4.0, "y": 5.0, "z": 6.12}],
        [{"tick": 20, "x": 2.0, "y": 3.0}, {"tick": 30, "x": 3.0, "y": 3.0}],
    ]


def test_grenade_normalization_preserves_infinities_and_coerces_missing_values():
    base = {"grenade_type": "CFlashbangProjectile", "grenade_entity_id": 1}
    frame = pd.DataFrame([
        {**base, "tick": "1", "x": "inf", "y": "-inf", "z": "inf"},
        {**base, "tick": 2, "x": True, "y": False, "z": "bad"},
        {**base, "tick": 3, "x": None, "y": 0, "z": 1},
        {**base, "tick": 4, "x": 1, "y": pd.NA, "z": 1},
        {**base, "tick": 5, "x": 1, "y": float("nan"), "z": 1},
        {**base, "tick": "bad", "x": 2, "y": 3, "z": 4},
        {**base, "tick": 6, "x": " -0.0 ", "y": " 2.5 ", "z": ""},
    ], index=[7, 7, 4, 4, 2, 2, 7])
    original_columns, original_index = frame.to_dict("list"), list(frame.index)

    class Parser:
        def parse_grenades(self, *, grenades):
            return frame

    trajectories = _extract_grenade_trajectories(Parser(), 64)

    assert len(trajectories) == 1
    assert trajectories[0]["points"] == [
        {"tick": 1, "x": float("inf"), "y": -float("inf"), "z": float("inf")},
        {"tick": 2, "x": 1.0, "y": 0.0},
        {"tick": 6, "x": 0.0, "y": 2.5},
    ]
    assert frame.to_dict("list") == original_columns
    assert frame.index == original_index


def test_grenade_normalization_keeps_boolean_and_scalar_subclass_conversion():
    class MissingNumber(int):
        def __ne__(self, _other):
            return True

    base = {"grenade_type": "CFlashbangProjectile", "grenade_entity_id": 1, "y": False}
    frame = pd.DataFrame([
        {**base, "tick": True, "x": Decimal("1.125"), "name": "Bool", "z": float("nan")},
        {**base, "tick": 0, "x": 2.0, "name": "Zero"},
        {**base, "tick": 1, "x": 3.0, "name": "One"},
        {**base, "tick": 1.0, "x": 4.0, "name": "Float"},
        {**base, "tick": MissingNumber(2), "x": 5.0, "name": "Missing"},
    ], index=[7, 7, 4, 4, 2])
    original_columns, original_index = frame.to_dict("list"), list(frame.index)

    class Parser:
        def parse_grenades(self, *, grenades):
            return frame

    trajectories = _extract_grenade_trajectories(Parser(), 64)

    assert len(trajectories) == 1
    assert trajectories[0]["actor"] == "Float"
    # Native table sorts float ticks before integer ticks; bool must become int.
    assert trajectories[0]["points"] == [
        {"tick": 1, "x": 4.0, "y": 0.0},
        {"tick": 0, "x": 2.0, "y": 0.0},
        {"tick": 1, "x": 1.12, "y": 0.0},
        {"tick": 1, "x": 3.0, "y": 0.0},
    ]
    assert frame.to_dict("list") == original_columns
    assert frame.index == original_index


@pytest.mark.parametrize("ticks, xs", [
    ([0, 1, 2, 3, 4], [0.0, 1e200, 0.0, 1.0, 1.0]),
    ([float("inf")], [0.0]),
])
def test_grenade_trajectory_preserves_overflow_errors(ticks, xs):
    class Parser:
        def parse_grenades(self, *, grenades):
            return pd.DataFrame({
                "grenade_type": ["CSmokeGrenadeProjectile"] * len(ticks),
                "grenade_entity_id": [1] * len(ticks),
                "tick": ticks,
                "x": xs,
                "y": [0.0] * len(ticks),
            })

    with pytest.raises(OverflowError):
        _extract_grenade_trajectories(Parser(), 64)


def test_smoke_trajectory_preserves_exact_movement_threshold_and_missing_height():
    frame = pd.DataFrame([
        {
            "grenade_type": "CSmokeGrenadeProjectile",
            "grenade_entity_id": entity,
            "tick": 100 + index * 10,
            "x": 0.0 if index == 0 else displacement,
            "y": 0.0,
        }
        for entity, displacement in ((2, 0.05), (3, 0.05000000000000001))
        for index in range(7)
    ])

    class Parser:
        def parse_grenades(self, *, grenades):
            return frame

    trajectories = _extract_grenade_trajectories(Parser(), 64)

    # No movement above the threshold retains the whole observed lifecycle.
    assert [point["tick"] for point in trajectories[0]["points"]] == list(range(100, 170, 10))
    assert trajectories[0]["end_tick"] == 160
    # Movement just above it retains exactly one stationary landing sample.
    assert [point["tick"] for point in trajectories[1]["points"]] == [100, 110, 120]
    assert trajectories[1]["end_tick"] == 120
    assert all("z" not in point for row in trajectories for point in row["points"])


def test_grenade_sampling_preserves_endpoint_and_duplicate_index_behavior():
    rows = [
        {
            "grenade_type": "CFlashbangProjectile", "grenade_entity_id": 1,
            "tick": index, "x": float(index), "y": 0.0,
        }
        for index in range(120)
    ]
    for duplicate_last_label in (False, True):
        labels = list(range(120))
        if duplicate_last_label:
            labels[-1] = 117
        frame = pd.DataFrame(rows, index=labels)

        class Parser:
            def parse_grenades(self, *, grenades):
                return frame

        trajectories = _extract_grenade_trajectories(Parser(), 64)
        expected_ticks = list(range(0, 120, 3))
        if not duplicate_last_label:
            expected_ticks.append(119)
        assert len(trajectories) == 1
        assert trajectories[0]["throw_tick"] == 0
        assert trajectories[0]["end_tick"] == 119
        assert [point["tick"] for point in trajectories[0]["points"]] == expected_ticks
        assert frame.to_dict(orient="records") == rows
        assert frame.index == labels


def test_grenade_trajectory_never_matches_a_different_known_actor():
    events = {1: [{"type": "grenade", "kind": "烟雾弹", "tick": 200, "actor": "Alpha"}]}
    trajectories = [{
        "kind": "烟雾弹",
        "actor": "Bravo",
        "throw_tick": 100,
        "end_tick": 199,
        "points": [{"tick": 100, "x": 0.0, "y": 0.0}, {"tick": 199, "x": 10.0, "y": 10.0}],
    }]
    windows = [{"round_number": 1, "start_tick": 50, "end_tick": 300}]

    _enrich_grenade_events(events, trajectories, windows, 64)

    assert "trajectory" not in events[1][0]
    assert "throw_tick" not in events[1][0]


def test_grenade_trajectory_starts_at_weapon_fire_release_position():
    trajectories = _extract_grenade_trajectories(_Parser(), 64)
    kind = trajectories[0]["kind"]
    events = {1: [{"type": "grenade", "kind": kind, "tick": 180, "actor": "Alpha"}]}
    fire_df = pd.DataFrame([
        {
            "tick": 158,
            "total_rounds_played": 0,
            "user_name": "Bravo",
            "user_steamid": "2",
            "weapon": "weapon_smokegrenade",
            "user_X": 999.0,
            "user_Y": 999.0,
        },
        {
            "tick": 147,
            "total_rounds_played": 0,
            "user_name": "Alpha",
            "user_steamid": "1",
            "weapon": "weapon_smokegrenade",
            "user_X": 72.0,
            "user_Y": 172.0,
            "user_Z": -80.0,
        },
    ])
    windows = [{"round_number": 1, "start_tick": 50, "end_tick": 300}]

    _enrich_grenade_events(events, trajectories, windows, 64, fire_df)

    grenade = events[1][0]
    assert grenade["throw_tick"] == 147
    assert grenade["trajectory"][0] == {
        "tick": 147,
        "x": 72.0,
        "y": 172.0,
        # Preserve projectile height/floor instead of the player's feet Z.
        "z": 20.0,
    }
    assert grenade["trajectory"][1]["tick"] == 160


def test_grenade_trajectory_ignores_a_stale_freeze_time_release_candidate():
    trajectories = _extract_grenade_trajectories(_Parser(), 64)
    kind = trajectories[0]["kind"]
    events = {1: [{"type": "grenade", "kind": kind, "tick": 180, "actor": "Alpha"}]}
    fire_df = pd.DataFrame([{
        "tick": 90,
        "total_rounds_played": 0,
        "user_name": "Alpha",
        "user_steamid": "1",
        "weapon": "weapon_smokegrenade",
        "user_X": -500.0,
        "user_Y": -500.0,
    }])
    windows = [{"round_number": 1, "start_tick": 50, "end_tick": 300}]

    _enrich_grenade_events(events, trajectories, windows, 64, fire_df)

    grenade = events[1][0]
    assert grenade["throw_tick"] == 160
    assert grenade["trajectory"][0]["tick"] == 160
    assert grenade["trajectory"][0]["x"] == 100.0


def test_build_match_workspace_reuses_shared_parse_for_all_views():
    deaths = pd.DataFrame([
        {
            "tick": 150,
            "total_rounds_played": 0,
            "attacker_name": "Alpha",
            "user_name": "Bravo",
            "weapon": "ak47",
            "headshot": True,
            "attacker_X": 100.0,
            "attacker_Y": 200.0,
            "attacker_Z": 50.0,
            "user_X": 300.0,
            "user_Y": 400.0,
            "user_Z": -25.0,
        },
        {
            "tick": 350,
            "total_rounds_played": 0,
            "attacker_name": "Bravo",
            "user_name": "Alpha",
            "weapon": "awp",
            "headshot": False,
        },
        {
            "tick": 510,
            "total_rounds_played": 0,
            "attacker_name": "Alpha",
            "user_name": "Bravo",
            "weapon": "glock",
            "headshot": False,
        },
    ])
    hurt = pd.DataFrame([
        {"tick": 149, "attacker_name": "Alpha", "user_name": "Bravo", "weapon": "ak47", "dmg_health": 120, "health": 0, "user_steamid": "2"},
        {"tick": 349, "attacker_name": "Bravo", "user_name": "Alpha", "weapon": "awp", "dmg_health": 100, "health": 0, "user_steamid": "1"},
    ])
    round_end = pd.DataFrame([
        {"tick": 250, "total_rounds_played": 1, "winner": 2, "reason": "TargetSaved"},
        {"tick": 500, "total_rounds_played": 2, "winner": 3, "reason": "TerroristsWin"},
    ])
    economy = pd.DataFrame([
        {"tick": 100, "name": "Alpha", "current_equip_value": 800, "cash_spent_this_round": 800, "start_balance": 800},
        {"tick": 100, "name": "Bravo", "current_equip_value": 800, "cash_spent_this_round": 800, "start_balance": 800},
        {"tick": 300, "name": "Alpha", "current_equip_value": 3000, "cash_spent_this_round": 3000, "start_balance": 3500},
        {"tick": 300, "name": "Bravo", "current_equip_value": 1500, "cash_spent_this_round": 1500, "start_balance": 2000},
    ])
    grenade = pd.DataFrame([
        {"tick": 180, "total_rounds_played": 0, "user_name": "Alpha", "user_X": 210.0, "user_Y": 310.0, "user_Z": 10.0},
    ])
    shared_events = {
        "events": deaths,
        "hurt_df": hurt,
        "fire_df": pd.DataFrame([
            {
                "tick": 175,
                "total_rounds_played": 0,
                "user_name": "Alpha",
                "weapon": "ak47",
                "user_X": 180.0,
                "user_Y": 280.0,
                "user_Z": 45.0,
                "user_yaw": 45.0,
                "user_pitch": -2.0,
            },
            {
                "tick": 176,
                "total_rounds_played": 0,
                "user_name": "Alpha",
                "weapon": "smokegrenade",
            },
        ]),
        "planted_df": pd.DataFrame([{
            "tick": 200,
            "total_rounds_played": 0,
            "user_name": "Alpha",
            "user_last_place_name": "BombsiteB",
            "user_X": 333.0,
            "user_Y": 444.0,
            "site": 485,
        }]),
        "defused_df": pd.DataFrame(),
        "bomb_exploded_df": pd.DataFrame([
            {"tick": 220, "total_rounds_played": 0, "user_name": "Alpha"},
            {"tick": 230, "total_rounds_played": 0, "user_name": "Alpha"},
        ]),
        "bomb_dropped_df": pd.DataFrame(),
        "bomb_pickup_df": pd.DataFrame([{
            "tick": 90,
            "total_rounds_played": 0,
            "user_name": "Alpha",
            "user_X": 120.0,
            "user_Y": 220.0,
        }]),
        "nade_batch": {"smokegrenade_detonate": grenade},
        "re_df_cached": round_end,
        "round_freeze_end_ticks_shared": {1: 100, 2: 300},
        "round_freeze_start_ticks_shared": {1: 50, 2: 260},
        "tick_to_round_shared": {100: 1, 300: 2},
        "economy_ticks_df": economy,
        "economy_map_shared": {1: {2: 4000, 3: 4000}, 2: {2: 15000, 3: 8000}},
        "name_to_final_team_shared": {"alpha": 2, "bravo": 3},
        "group_side_by_round_shared": {1: {2: 2, 3: 3}, 13: {2: 3, 3: 2}},
    }
    facts = _SharedFacts(
        round_end_tick_map={1: 250, 2: 500},
        match_summary=(1, 1, "2026-07-22", 5, "Alpha Team", "Bravo Team"),
        demo_max_tick=500,
    )

    result = build_match_workspace(
        map_name="de_mirage",
        tick_rate=64,
        match_start_tick=1,
        shared_events=shared_events,
        shared_facts=facts,
        player_results={"Alpha": {}, "Bravo": {}},
        parser=_Parser(),
    )

    assert result["version"] == 1
    assert result["algorithm_version"] == MATCH_WORKSPACE_ALGORITHM_VERSION
    assert result["team_a_name"] == "Alpha Team"
    assert result["team_b_name"] == "Bravo Team"
    assert len(result["players"]) == 2
    assert {row["name"]: row["kills"] for row in result["players"]} == {"Alpha": 1, "Bravo": 1}
    assert len(result["rounds"]) == 2
    assert result["rounds"][0]["winner_team_key"] == "a"
    assert result["rounds"][1]["winner_team_key"] == "b"
    assert result["rounds"][0]["round_end_tick"] == 250
    assert result["rounds"][0]["end_tick"] == 259
    assert result["rounds"][0]["team_a_score_after"] == 1
    assert result["rounds"][1]["team_b_score_after"] == 1
    kill = next(event for event in result["rounds"][0]["events"] if event["type"] == "kill")
    assert kill["actor_x"] == 100.0
    assert kill["actor_z"] == 50.0
    assert kill["target_z"] == -25.0
    smoke = next(event for event in result["rounds"][0]["events"] if event["type"] == "grenade")
    assert smoke["kind"] == "烟雾弹"
    assert smoke["x"] == 210.0
    assert smoke["y"] == 310.0
    assert smoke["z"] == 10.0
    assert smoke["throw_tick"] == 160
    assert len(smoke["trajectory"]) == 3
    assert [point["z"] for point in smoke["trajectory"]] == [20.0, 30.0, 10.0]
    plant = next(event for event in result["rounds"][0]["events"] if event["type"] == "plant")
    assert plant["site"] == "B"
    assert plant["x"] == 333.0
    assert plant["y"] == 444.0
    assert result["rounds"][0]["bomb_initial_carrier"] == "Alpha"
    assert result["rounds"][0]["site"] == "B"
    assert result["rounds"][0]["team_a_economy"] == "pistol"
    assert len([event for event in result["rounds"][0]["events"] if event["type"] == "explode"]) == 1
    assert not any(event.get("tick") == 510 for round_data in result["rounds"] for event in round_data["events"])
    assert result["rounds"][1]["events"][0]["actor"] == "Bravo"
    assert result["rounds"][0]["shots"] == [{
        "tick": 175,
        "actor": "Alpha",
        "weapon": "ak47",
        "yaw": 45.0,
        "pitch": -2.0,
        "x": 180.0,
        "y": 280.0,
        "z": 45.0,
    }]
    by_name = {row["name"]: row for row in result["players"]}
    # Overkill 120 on full HP still counts as 100 → ADR 50.0 across 2 rounds.
    assert by_name["Alpha"]["adr"] == 50.0
    assert by_name["Bravo"]["adr"] == 50.0
    assert "Alpha Team" in result["rounds"][0]["headline"]
    assert "A 队" not in result["rounds"][0]["headline"]
    assert "clutch_attempts" in by_name["Alpha"]
    assert "clutch_wins" in by_name["Alpha"]
    assert "rating" not in by_name["Alpha"]
    assert "rating" not in by_name["Bravo"]
    assert "mvp_player" not in result["summary"]
    assert "mvp_kills" not in result["summary"]
    assert "mvp_adr" not in result["summary"]
    assert "rating" not in result["derived_fields"]
    assert "mvp_player" not in result["derived_fields"]
    assert result["phase_meta"] == {
        "halftime_round": 13,
        "regulation_end_round": 24,
    }
    for round_data in result["rounds"]:
        assert isinstance(round_data["special_events"], list)


def test_player_stats_records_clutch_max_opponents_and_multikill():
    """Clutch uses max opponents when solo; 4+ kills emit multikill."""
    roster = [
        {"name": "Alice", "steamid64": "1", "team_num": 2},
        {"name": "Bob", "steamid64": "2", "team_num": 2},
        {"name": "Carl", "steamid64": "3", "team_num": 2},
        {"name": "Dan", "steamid64": "4", "team_num": 2},
        {"name": "Eve", "steamid64": "5", "team_num": 3},
        {"name": "Frank", "steamid64": "6", "team_num": 3},
        {"name": "Gina", "steamid64": "7", "team_num": 3},
        {"name": "Hank", "steamid64": "8", "team_num": 3},
    ]
    player_team = {
        "alice": "a", "bob": "a", "carl": "a", "dan": "a",
        "eve": "b", "frank": "b", "gina": "b", "hank": "b",
    }
    # Round 1: teammates die → Alice 1v4; she then gets 4 kills and wins.
    events_by_round = {
        1: [
            {"type": "kill", "actor": "Eve", "target": "Bob", "assister": "", "headshot": False, "weapon": "ak47"},
            {"type": "kill", "actor": "Eve", "target": "Carl", "assister": "", "headshot": False, "weapon": "ak47"},
            {"type": "kill", "actor": "Eve", "target": "Dan", "assister": "", "headshot": False, "weapon": "ak47"},
            {"type": "kill", "actor": "Alice", "target": "Eve", "assister": "", "headshot": True, "weapon": "ak47"},
            {"type": "kill", "actor": "Alice", "target": "Frank", "assister": "", "headshot": False, "weapon": "ak47"},
            {"type": "kill", "actor": "Alice", "target": "Gina", "assister": "", "headshot": False, "weapon": "ak47"},
            {"type": "kill", "actor": "Alice", "target": "Hank", "assister": "", "headshot": False, "weapon": "ak47"},
        ],
    }
    stats, special_events_by_round = _player_stats(
        roster=roster,
        player_results={},
        events_by_round=events_by_round,
        hurt_df=pd.DataFrame(),
        player_team=player_team,
        round_numbers=[1],
        economy_rows_by_player={},
        windows=[{"round_number": 1, "freeze_end_tick": 100, "end_tick": 500}],
        round_winner_team={1: "a"},
    )

    events = special_events_by_round[1]
    clutch = next(e for e in events if e["type"] == "clutch" and e["player"] == "Alice")
    assert clutch == {
        "type": "clutch",
        "player": "Alice",
        "team_key": "a",
        "opponents": 4,
        "won": True,
    }
    multikill = next(e for e in events if e["type"] == "multikill" and e["player"] == "Alice")
    assert multikill == {
        "type": "multikill",
        "player": "Alice",
        "team_key": "a",
        "kills": 4,
    }
    by_name = {row["name"]: row for row in stats}
    assert "rating" not in by_name["Alice"]
    assert by_name["Alice"]["clutch_wins"] == 1
    assert by_name["Alice"]["four_kill_rounds"] == 1


def test_round_headline_keeps_help_copy_except_losing_triple():
    player_team = {"zywoo": "a", "s1mple": "b"}

    assert _round_headline(
        kill_counts=Counter({"ZywOo": 3, "s1mple": 1}),
        player_team=player_team,
        winner_key="a",
        winner_label="Team A",
        site="B",
        round_number=12,
    ) == "ZywOo 三杀帮助 Team A 拿下回合"

    assert _round_headline(
        kill_counts=Counter({"狩猎的瞬间的心态": 3, "XTangRay": 1}),
        player_team={"狩猎的瞬间的心态": "a", "xtangray": "b"},
        winner_key="b",
        winner_label="Team B",
        site="A",
        round_number=12,
    ) == "狩猎的瞬间的心态 三杀未能赢下回合，Team B 获胜"

    assert _round_headline(
        kill_counts=Counter({"XTangRay": 2, "ZywOo": 1}),
        player_team={"xtangray": "b", "zywoo": "a"},
        winner_key="a",
        winner_label="Team A",
        site="A",
        round_number=5,
    ) == "Team A 在 A 区下包后赢下回合"

    assert _round_headline(
        kill_counts=Counter({"ZywOo": 2}),
        player_team=player_team,
        winner_key="a",
        winner_label="Team A",
        site=None,
        round_number=1,
    ) == "ZywOo 双杀帮助 Team A 拿下回合"
