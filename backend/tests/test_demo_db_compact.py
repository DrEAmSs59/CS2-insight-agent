import asyncio
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import aiosqlite
import pytest

from app.demo_db import DemoDB


def _run(coro):
    return asyncio.run(coro)


async def _seed_demo(
    db: DemoDB,
    root: Path,
    name: str,
    *,
    player_name: str,
    kills: int,
    clip_count: int,
    status: str = "done",
    rounds: int = 24,
    duration_mins: float = 36.5,
    match_date: str = "2026-07-15T10:00:00Z",
    steam_id64: str = "76561198000000001",
    account_id: str = "39734273",
) -> int:
    demo_path = str(root / name)
    demo_id, inserted = await db.add_demo(
        demo_path,
        file_size=1024,
        source="Faceit",
        status=status,
    )
    assert inserted is True
    await db.update_lightweight_meta(
        demo_path,
        {
            "map_name": "de_mirage",
            "total_rounds": rounds,
            "team_a_score": 13,
            "team_b_score": 11,
            "team_a_name": "Alpha",
            "team_b_name": "Bravo",
            "duration_mins": duration_mins,
            "match_date": match_date,
        },
    )
    await db.replace_demo_player_stats(
        demo_id,
        demo_path,
        [
            {
                "name": player_name,
                "steam_id64": steam_id64,
                "account_id": account_id,
                "team_number": 2,
                "team_name": "Alpha",
                "kills": kills,
                "deaths": 10,
                "assists": 4,
            }
        ],
    )
    await db.save_result(
        demo_path,
        {
            "auto_target_player": player_name,
            "analyzed_target_players": [player_name, f"{player_name} teammate"],
            "players": {
                player_name: {"clips": []},
                f"{player_name} teammate": {"clips": []},
            },
            "clips": [
                {
                    "id": index,
                    "payload": "x" * 4096,
                    "category": "highlight",
                    "kill_count": 4 if index == 0 else 5,
                }
                for index in range(clip_count)
            ],
            "match_meta": {"target_player": player_name},
        },
    )
    return demo_id


def test_persist_demo_ingest_writes_metadata_roster_and_status_atomically(tmp_path: Path):
    async def scenario():
        db = DemoDB(tmp_path / "ingest.sqlite3")
        await db.init_db()
        demo_path = str(tmp_path / "match.dem")
        demo_id, _ = await db.add_demo(demo_path, status="pending")
        await db.persist_demo_ingest(
            demo_id,
            demo_path,
            meta={"map_name": "de_nuke", "total_rounds": 24},
            source="Faceit",
            players=[{"name": "alpha", "kills": 12, "deaths": 6}],
            roster_demo_path=demo_path,
            roster_cache_version=3,
            source_file_size=123,
            source_mtime_ns=456,
            parsed_at="2026-08-13T00:00:00+00:00",
        )
        return (
            await db.get_demo_by_id(demo_id),
            await db.list_demo_player_stats(demo_id),
            await db.get_demo_roster_cache(demo_id),
        )

    row, players, roster_cache = _run(scenario())
    assert row["status"] == "loaded"
    assert row["map_name"] == "de_nuke"
    assert row["source"] == "Faceit"
    assert players[0]["player_name"] == "alpha"
    assert roster_cache["state"] == "ready"
    assert roster_cache["row_count"] == 1


def test_persist_demo_ingest_rolls_back_every_field_on_roster_failure(tmp_path: Path):
    async def scenario():
        db = DemoDB(tmp_path / "ingest-rollback.sqlite3")
        await db.init_db()
        demo_path = str(tmp_path / "match.dem")
        demo_id, _ = await db.add_demo(demo_path, status="pending")
        async with aiosqlite.connect(db.db_path) as conn:
            await conn.execute(
                """
                CREATE TRIGGER fail_ingest_player
                BEFORE INSERT ON demo_player_stats
                BEGIN
                    SELECT RAISE(ABORT, 'forced ingest failure');
                END
                """
            )
            await conn.commit()
        with pytest.raises(sqlite3.IntegrityError, match="forced ingest failure"):
            await db.persist_demo_ingest(
                demo_id,
                demo_path,
                meta={"map_name": "de_nuke", "total_rounds": 24},
                source="Faceit",
                players=[{"name": "alpha"}],
                roster_demo_path=demo_path,
                roster_cache_version=3,
                source_file_size=123,
                source_mtime_ns=456,
                parsed_at="2026-08-13T00:00:00+00:00",
            )
        return (
            await db.get_demo_by_id(demo_id),
            await db.list_demo_player_stats(demo_id),
            await db.get_demo_roster_cache(demo_id),
        )

    row, players, roster_cache = _run(scenario())
    assert row["status"] == "pending"
    assert row["map_name"] is None
    assert row["source"] is None
    assert players == []
    assert roster_cache is None


def test_compact_list_uses_materialized_summary_and_two_selects(tmp_path: Path, monkeypatch):
    async def scenario():
        db = DemoDB(tmp_path / "compact.sqlite3")
        await db.init_db()
        ids = [
            await _seed_demo(
                db,
                tmp_path,
                f"match-{index}.dem",
                player_name=f"Player {index}",
                kills=20 + index,
                clip_count=index,
            )
            for index in range(1, 4)
        ]

        statements: list[str] = []
        original_execute = aiosqlite.Connection.execute

        def recording_execute(self, sql, parameters=None):
            statements.append(" ".join(str(sql).split()))
            return original_execute(self, sql, parameters)

        monkeypatch.setattr(aiosqlite.Connection, "execute", recording_execute)

        rows = await db.list_demos_compact(limit=20)

        assert [row["id"] for row in rows] == list(reversed(ids))
        assert rows[0]["has_result"] is True
        assert rows[0]["clip_count"] == 3
        assert rows[0]["primary_target"] == "Player 3"
        assert rows[0]["analyzed_targets"] == ["Player 3", "Player 3 teammate"]
        assert rows[0]["four_k_count"] == 1
        assert rows[0]["five_k_count"] == 2
        assert "result" not in rows[0]
        assert rows[0]["players"][0]["steam_id64"] == "76561198000000001"
        assert rows[0]["players"][0]["steamid64"] == "76561198000000001"
        assert rows[0]["players"][0]["team"] == 2

        select_statements = [sql for sql in statements if sql.upper().startswith("SELECT")]
        assert len(select_statements) == 2
        assert all("result_json" not in sql for sql in select_statements)

    _run(scenario())


def test_find_existing_filenames_uses_one_batch_result(tmp_path: Path):
    async def scenario():
        db = DemoDB(tmp_path / "filenames.sqlite3")
        await db.init_db()
        await db.add_demo(str(tmp_path / "match730_1.dem"), status="loaded")
        await db.add_demo(str(tmp_path / "match730_2.dem"), status="loaded")

        existing = await db.find_existing_filenames(
            ["match730_1.dem", "missing.dem", "match730_2.dem", "match730_1.dem"]
        )

        assert existing == {"match730_1.dem", "match730_2.dem"}

    _run(scenario())


def test_keyboard_input_flag_is_migrated_persisted_listed_and_cleared(tmp_path: Path):
    async def scenario():
        db_path = tmp_path / "keyboard-flag.sqlite3"
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                """
                CREATE TABLE demo_files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    path TEXT UNIQUE NOT NULL,
                        filename TEXT NOT NULL,
                        file_size INTEGER,
                        map_name TEXT,
                        total_rounds INTEGER,
                        team_a_score INTEGER,
                        team_b_score INTEGER,
                        team_a_name TEXT,
                        team_b_name TEXT,
                        duration_mins REAL,
                        match_date TEXT,
                        status TEXT NOT NULL DEFAULT 'pending',
                        added_at TEXT NOT NULL,
                        parsed_at TEXT,
                        error_msg TEXT,
                        display_name TEXT,
                        source TEXT,
                        watch_root TEXT,
                        remark TEXT
                )
                """
            )
        db = DemoDB(db_path)
        await db.init_db()
        demo_path = str(tmp_path / "missing-input.dem")
        demo_id, _ = await db.add_demo(demo_path, status="done")
        await db.save_result(
            demo_path,
            {
                "auto_target_player": "alpha",
                "clips": [],
                "has_player_keyboard_input": False,
            },
        )
        full = await db.get_demo_list_item(demo_id)
        compact = (await db.list_demos_compact())[0]
        await db.clear_result(demo_path)
        cleared = await db.get_demo_by_id(demo_id)
        return full, compact, cleared

    full, compact, cleared = _run(scenario())
    assert full["has_player_keyboard_input"] == 0
    assert compact["has_player_keyboard_input"] == 0
    assert cleared["has_player_keyboard_input"] is None


def test_init_backfills_summary_for_legacy_match_results(tmp_path: Path):
    db_path = tmp_path / "legacy.sqlite3"
    demo_path = str(tmp_path / "legacy.dem")
    seed_db = DemoDB(db_path)
    _run(seed_db.init_db())
    _run(seed_db.add_demo(demo_path, status="done"))
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO match_results(demo_path, result_json, created_at) VALUES (?, ?, ?)",
            (
                demo_path,
                json.dumps(
                    {
                        "auto_target_player": "Legacy",
                        "clips": [{"id": 1}, {"id": 2}],
                        "match_meta": {
                            "map_name": "de_ancient",
                            "total_rounds": 21,
                            "team_a_score": 13,
                            "team_b_score": 8,
                            "team_a_name": "Legacy A",
                            "team_b_name": "Legacy B",
                            "duration_mins": 31.5,
                            "match_date": "2026-01-01T08:00:00Z",
                        },
                    }
                ),
                "2026-01-01T00:00:00Z",
            ),
        )

    async def scenario():
        db = DemoDB(db_path)
        await db.init_db()
        rows = await db.list_demos_compact()
        assert len(rows) == 1
        assert rows[0]["has_result"] is True
        assert rows[0]["clip_count"] == 2
        assert rows[0]["primary_target"] == "Legacy"
        assert rows[0]["map_name"] == "de_ancient"
        assert rows[0]["total_rounds"] == 21
        assert rows[0]["team_a_score"] == 13
        assert rows[0]["team_b_score"] == 8

        await db.clear_result(demo_path)
        cleared = await db.list_demos_compact()
        assert cleared[0]["has_result"] is False
        assert cleared[0]["clip_count"] == 0
        assert cleared[0]["primary_target"] is None

    _run(scenario())


def test_save_result_rolls_back_result_and_all_timelines_together(tmp_path: Path, monkeypatch):
    async def scenario():
        db = DemoDB(tmp_path / "atomic-result.sqlite3")
        await db.init_db()
        demo_path = str(tmp_path / "match.dem")
        await db.add_demo(demo_path, status="done")
        old_player = {
            "round_timeline": [
                {
                    "round_number": 1,
                    "events": [{"id": "old-kill", "type": "kill", "tick": 100}],
                }
            ]
        }
        await db.save_result(
            demo_path,
            {"auto_target_player": "alpha", "clips": [{"id": "old"}], **old_player},
        )

        original = db._replace_timeline_events_in_connection

        async def fail_on_second_player(conn, path, target_player, result, *, created_at):
            await original(
                conn,
                path,
                target_player,
                result,
                created_at=created_at,
            )
            if target_player == "bravo":
                raise RuntimeError("simulated timeline write failure")

        monkeypatch.setattr(db, "_replace_timeline_events_in_connection", fail_on_second_player)
        with pytest.raises(RuntimeError, match="simulated timeline write failure"):
            await db.save_result(
                demo_path,
                {"auto_target_player": "alpha", "clips": [{"id": "new"}]},
                timeline_results={
                    "alpha": {"round_timeline": []},
                    "bravo": {"round_timeline": []},
                },
            )

        assert (await db.get_result(demo_path))["clips"] == [{"id": "old"}]
        async with aiosqlite.connect(db.db_path) as conn:
            row = await (
                await conn.execute(
                    "SELECT event_id FROM demo_timeline_events WHERE demo_path = ?",
                    (demo_path,),
                )
            ).fetchone()
        assert row == ("old-kill",)

    _run(scenario())


def test_init_preserves_legacy_parser_id_when_adding_user_id(tmp_path: Path):
    db_path = tmp_path / "legacy-roster.sqlite3"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE demo_player_stats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                demo_id INTEGER NOT NULL,
                demo_path TEXT NOT NULL,
                steam_id64 TEXT,
                steam_id TEXT,
                account_id TEXT,
                player_name TEXT NOT NULL,
                normalized_name TEXT,
                team_name TEXT,
                team_number INTEGER,
                kills INTEGER DEFAULT 0,
                deaths INTEGER DEFAULT 0,
                assists INTEGER DEFAULT 0,
                kd REAL DEFAULT 0,
                indexed_at TEXT NOT NULL
            )
            """
        )
        conn.executemany(
            """
            INSERT INTO demo_player_stats(
                demo_id, demo_path, steam_id64, steam_id, account_id,
                player_name, normalized_name, team_number, indexed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (1, "perfect.dem", None, None, "17", "Perfect", "perfect", 2, "old"),
                (
                    2,
                    "faceit.dem",
                    "76561198000000002",
                    None,
                    "21",
                    "Faceit",
                    "faceit",
                    3,
                    "old",
                ),
            ],
        )
        conn.commit()

    async def scenario():
        db = DemoDB(db_path)
        await db.init_db()
        perfect = (await db.list_demo_player_stats(1))[0]
        faceit = (await db.list_demo_player_stats(2))[0]
        assert perfect["user_id"] == "17"
        assert perfect["account_id"] is None
        assert faceit["user_id"] == "21"
        assert faceit["account_id"] == "39734274"
        # Legacy rows have no validity metadata and are lazily rebuilt before
        # they can be trusted as a parser cache.
        assert await db.get_demo_roster_cache(1) is None
        assert await db.get_demo_roster_cache(2) is None

    _run(scenario())


def test_filtered_ids_apply_player_stats_without_player_query(tmp_path: Path):
    async def scenario():
        db = DemoDB(tmp_path / "ids.sqlite3")
        await db.init_db()
        strong_id = await _seed_demo(
            db,
            tmp_path,
            "strong.dem",
            player_name="Alice",
            kills=25,
            clip_count=2,
        )
        quiet_id = await _seed_demo(
            db,
            tmp_path,
            "quiet.dem",
            player_name="Bob",
            kills=4,
            clip_count=0,
            rounds=12,
            duration_mins=18.0,
            match_date="2026-06-01T10:00:00Z",
            steam_id64="76561198000000002",
            account_id="39734274",
        )
        await _seed_demo(
            db,
            tmp_path,
            "pending.dem",
            player_name="Alice",
            kills=30,
            clip_count=1,
            status="pending",
        )

        filter_expectations = [
            ({"min_kills": 20}, [strong_id]),
            ({"player_query": "ali"}, [strong_id]),
            ({"steam_query": "00000001"}, [strong_id]),
            ({"steam_query": "39734274"}, [quiet_id]),
            ({"rounds_min": 20}, [strong_id]),
            ({"rounds_max": 20}, [quiet_id]),
            ({"duration_min": 30}, [strong_id]),
            ({"duration_max": 20}, [quiet_id]),
            ({"date_from": "2026-07-01"}, [strong_id]),
            ({"date_to": "2026-06-30"}, [quiet_id]),
        ]
        for filters, expected_ids in filter_expectations:
            assert await db.list_filtered_demo_ids(filters=filters) == expected_ids
            compact_rows = await db.list_demos_compact(filters=filters)
            assert [row["id"] for row in compact_rows] == expected_ids
        assert await db.list_filtered_demo_ids(name_query="strong") == [strong_id]

    _run(scenario())


def test_date_filter_accepts_browser_local_day_as_utc_bounds(tmp_path: Path):
    async def scenario():
        db = DemoDB(tmp_path / "timezone.sqlite3")
        await db.init_db()
        demo_id = await _seed_demo(
            db,
            tmp_path,
            "local-july-15.dem",
            player_name="Timezone",
            kills=12,
            clip_count=0,
            match_date="2026-07-14T16:30:00Z",
        )

        local_day_bounds = {
            "date_from": "2026-07-14T16:00:00.000Z",
            "date_to": "2026-07-15T15:59:59.999Z",
        }
        assert await db.list_filtered_demo_ids(filters=local_day_bounds) == [demo_id]
        assert await db.list_filtered_demo_ids(
            filters={"date_to": "2026-07-14"}
        ) == [demo_id]
        assert await db.list_filtered_demo_ids(
            filters={"date_from": "2026-07-15T16:00:00.000Z"}
        ) == []

    _run(scenario())


def test_batch_detail_preserves_full_result_and_avoids_player_n_plus_one(
    tmp_path: Path,
    monkeypatch,
):
    async def scenario():
        db = DemoDB(tmp_path / "batch.sqlite3")
        await db.init_db()
        first_id = await _seed_demo(
            db,
            tmp_path,
            "first.dem",
            player_name="First",
            kills=18,
            clip_count=1,
        )
        second_id = await _seed_demo(
            db,
            tmp_path,
            "second.dem",
            player_name="Second",
            kills=19,
            clip_count=2,
        )

        statements: list[str] = []
        original_execute = aiosqlite.Connection.execute

        def recording_execute(self, sql, parameters=None):
            statements.append(" ".join(str(sql).split()))
            return original_execute(self, sql, parameters)

        monkeypatch.setattr(aiosqlite.Connection, "execute", recording_execute)
        rows = await db.get_demo_list_items([first_id, second_id, first_id])

        assert [row["id"] for row in rows] == [first_id, second_id]
        assert len(rows[0]["result"]["clips"]) == 1
        assert len(rows[1]["result"]["clips"]) == 2
        assert rows[0]["players"][0]["player_name"] == "First"
        assert rows[0]["players"][0]["account_id"] == "39734273"

        select_statements = [sql for sql in statements if sql.upper().startswith("SELECT")]
        assert len(select_statements) == 2

        statements.clear()
        single = await db.get_demo_list_item(second_id)
        assert single is not None
        assert single["result"]["auto_target_player"] == "Second"
        assert single["players"][0]["steamid64"] == "76561198000000001"

    _run(scenario())


def test_selection_indexes_legacy_results_once_and_replaces_them_on_reparse(tmp_path, monkeypatch):
    async def scenario():
        db = DemoDB(tmp_path / "selection.sqlite3")
        await db.init_db()
        path = str(tmp_path / "selected.dem")
        demo_id, _ = await db.add_demo(path)
        workspace = {"version": 1, "algorithm_version": "v1", "rounds": [{}],
                     "cosmetics": [{"item_id": 2**63 + 5}]}
        clip = {"category": "compilation", "compilation_kind": "freeze_to_death",
                "freeze_to_death_round_filter": [2, 4]}
        result = {"players": {"alpha": {"clips": [clip]}}, "analysis_workspace": workspace}
        await db.save_result(path, result)
        async with aiosqlite.connect(db.db_path) as conn:
            await conn.execute("ALTER TABLE demo_result_summaries DROP COLUMN analysis_index_json")
            await conn.commit()
        await db.init_db()
        legacy, = await db.get_demo_list_items([demo_id], summary_only=True)
        assert legacy["analysis_index"] == {"players": ["alpha"], "algorithm_version": "v1",
                                             "freeze_to_death_round_filter": [2, 4]}
        assert "result" not in legacy
        assert (await db.get_analysis_workspace(path))["cosmetics"][0]["item_id"] == str(2**63 + 5)
        assert await db.get_analysis_workspace("unknown") is None
        workspace["algorithm_version"] = "v2"
        await db.save_result(path, result)
        statements = []
        execute = aiosqlite.Connection.execute

        def log_sql(self, sql, parameters=None):
            statements.append(sql)
            return execute(self, sql, parameters)

        monkeypatch.setattr(aiosqlite.Connection, "execute", log_sql)
        updated, = await DemoDB(db.db_path).get_demo_list_items([demo_id], summary_only=True)
        assert updated["analysis_index"]["algorithm_version"] == "v2"
        assert not any("match_results" in statement for statement in statements)

    _run(scenario())


def test_batch_detail_isolates_corrupt_result_json(tmp_path: Path):
    async def scenario():
        db = DemoDB(tmp_path / "corrupt.sqlite3")
        await db.init_db()
        demo_id = await _seed_demo(
            db,
            tmp_path,
            "corrupt.dem",
            player_name="Corrupt",
            kills=1,
            clip_count=1,
        )
        async with aiosqlite.connect(db.db_path) as conn:
            await conn.execute(
                "UPDATE match_results SET result_json = ? WHERE demo_path = ?",
                ("{not-json", str(tmp_path / "corrupt.dem")),
            )
            await conn.commit()

        rows = await db.get_demo_list_items([demo_id])
        assert len(rows) == 1
        assert rows[0]["result"] is None
        assert "损坏的解析结果" in rows[0]["result_error"]

    _run(scenario())


def test_library_sort_precedes_pagination_for_each_key_and_filtered_rosters(tmp_path: Path):
    async def scenario():
        db = DemoDB(tmp_path / "sort.sqlite3")
        await db.init_db()
        async with aiosqlite.connect(db.db_path) as conn:
            await conn.executemany(
                "INSERT INTO demo_files(id,path,filename,status,added_at,file_size,map_name,duration_mins,total_rounds) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                [
                    (1, "one", "z.dem", "error", "2026-01-03", 50, "Mirage", 3.5, 10),
                    (2, "two", "a.dem", "done", "2026-01-01", None, "Dust", None, 0),
                    (3, "three", "B.dem", "ERROR", "2026-01-01", 50, "Mirage", 1.5, None),
                    (4, "four", "y.dem", "loaded", "2026-01-02", 12, None, 2.5, 8),
                    (5, "pending", "0.dem", "pending", "2025-01-01", 0, None, None, None),
                ],
            )
            await conn.executemany(
                "INSERT INTO demo_player_stats(demo_id,demo_path,player_name,kills,indexed_at) VALUES(?,?,?,?,?)",
                [(i, str(i), name, 1, "2026-01-01") for i in range(1, 6) for name in ("A", "B")],
            )
            await conn.commit()
            plan = await conn.execute(
                "EXPLAIN QUERY PLAN SELECT d.id FROM demo_files d WHERE d.status != 'pending' "
                + db._compact_order_by("library", "desc") + " LIMIT 2"
            )
            assert any("idx_demo_files_library_sort" in row[3] for row in await plan.fetchall())
        cases = {
            "library": ([3, 1, 4, 2], [1, 3, 4, 2]),
            "date": ([3, 2, 4, 1], [1, 4, 3, 2]),
            "size": ([2, 4, 3, 1], [3, 1, 4, 2]),
            "map": ([4, 2, 3, 1], [3, 1, 2, 4]),
            "duration": ([2, 3, 4, 1], [1, 4, 3, 2]),
            "rounds": ([3, 2, 4, 1], [1, 4, 2, 3]),
            "filename": ([2, 3, 4, 1], [1, 4, 3, 2]),
        }
        for key, (ascending, descending) in cases.items():
            for direction, expected in (("asc", ascending), ("desc", descending)):
                for filters in (None, {"min_kills": 1}):
                    for offset in (0, 2, 4):
                        rows = await db.list_demos_compact(
                            limit=2, offset=offset, sort_key=key, sort_dir=direction, filters=filters,
                        )
                        assert [r["id"] for r in rows] == expected[offset:offset + 2], (key, direction, filters)

        # Pinyin: 阿(a), 波(bo), 陈(chen), 张(zhang); code point order differs.
        async with aiosqlite.connect(db.db_path) as conn:
            await conn.executemany(
                "UPDATE demo_files SET filename = ? WHERE id = ?",
                [("张.dem", 1), ("阿.dem", 2), ("陈.dem", 3), ("波.dem", 4)],
            )
            await conn.commit()
        expected = [2, 4, 3, 1] if sys.platform == "win32" else [1, 4, 2, 3]
        for offset in (0, 2):
            rows = await db.list_demos_compact(limit=2, offset=offset, sort_key="filename", sort_dir="asc")
            assert [row["id"] for row in rows] == expected[offset:offset + 2]

    _run(scenario())
