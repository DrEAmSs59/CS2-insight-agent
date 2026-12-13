"""SQLite storage for watched demo files and parse results."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable, Literal, Optional

import aiosqlite

from .econ_item_ids import json_safe_item_id
from .features.demo_library.text_sort import library_text_sort_key

logger = logging.getLogger(__name__)

DemoListFilters = dict[str, Any]
DemoListSort = Literal["library", "date", "size", "duration", "rounds", "map", "filename"]

_RESULT_SUMMARY_VERSION = 2
_RESULT_SUMMARY_BACKFILL_BATCH = 100
_STEAM_ID64_ACCOUNT_BASE = 76561197960265728


def _summarize_result(
    result: dict[str, Any],
) -> tuple[int, str | None, list[str], int, int]:
    """Return the compact, list-safe summary stored alongside a full result.

    ``clip_count`` follows the existing UI's primary-player semantics: the
    top-level ``clips`` list wins, then the primary player's nested result is
    used as a compatibility fallback for older multi-player payloads.
    """
    primary_target = str(result.get("auto_target_player") or "").strip()
    meta = result.get("match_meta")
    if not primary_target and isinstance(meta, dict):
        primary_target = str(meta.get("target_player") or "").strip()
    if not primary_target:
        analyzed = result.get("analyzed_target_players")
        if isinstance(analyzed, list):
            primary_target = next(
                (value.strip() for value in analyzed if isinstance(value, str) and value.strip()),
                "",
            )

    analyzed_targets: list[str] = []
    seen_targets: set[str] = set()

    def add_target(value: object) -> None:
        if not isinstance(value, str):
            return
        clean = value.strip()
        if not clean or clean in seen_targets:
            return
        seen_targets.add(clean)
        analyzed_targets.append(clean)

    clips = result.get("clips")
    players = result.get("players")
    successful_targets = []
    if isinstance(players, dict):
        for value, player_result in players.items():
            if isinstance(player_result, dict):
                successful_targets.append(value)
                add_target(value)
    if not successful_targets:
        analyzed = result.get("analyzed_target_players")
        if isinstance(analyzed, list):
            for value in analyzed:
                add_target(value)
    if not isinstance(clips, list) and isinstance(players, dict):
        player_result = players.get(primary_target) if primary_target else None
        if not isinstance(player_result, dict):
            player_result = next(
                (value for value in players.values() if isinstance(value, dict)),
                None,
            )
        clips = player_result.get("clips") if isinstance(player_result, dict) else None

    add_target(primary_target)
    four_k_count = 0
    five_k_count = 0
    if isinstance(clips, list):
        for clip in clips:
            if not isinstance(clip, dict) or clip.get("category") != "highlight":
                continue
            try:
                kill_count = int(clip.get("kill_count") or 0)
            except (TypeError, ValueError):
                continue
            if kill_count == 4:
                four_k_count += 1
            elif kill_count >= 5:
                five_k_count += 1

    return (
        len(clips) if isinstance(clips, list) else 0,
        primary_target or None,
        analyzed_targets,
        four_k_count,
        five_k_count,
    )


def _analysis_index(result: dict[str, Any]) -> str:
    """Only the facts needed to select players and decide if opening requires a parse."""
    workspace = result.get("analysis_workspace")
    players = result.get("players")
    index = {}
    if isinstance(players, dict):
        index["players"] = [name for name, data in players.items() if isinstance(data, dict)]
    if (isinstance(workspace, dict) and workspace.get("version")
            and isinstance(workspace.get("rounds"), list) and workspace["rounds"]):
        index["algorithm_version"] = workspace.get("algorithm_version")
    primary = str(result.get("auto_target_player") or "").strip()
    clips = result.get("clips")
    if isinstance(players, dict) and players:
        reference = players.get(primary, next(iter(players.values())))
        if isinstance(reference, dict):
            clips = reference.get("clips")
    if isinstance(clips, list):
        for clip in clips:
            if (isinstance(clip, dict) and clip.get("category") == "compilation"
                    and clip.get("compilation_kind") == "freeze_to_death"):
                index["freeze_to_death_round_filter"] = clip.get("freeze_to_death_round_filter")
                break
    return json.dumps(index, ensure_ascii=False)


def _result_match_meta(result: dict[str, Any], primary_target: str | None) -> dict[str, Any]:
    meta = result.get("match_meta")
    if isinstance(meta, dict):
        return meta
    players = result.get("players")
    if not isinstance(players, dict):
        return {}
    player_result = players.get(primary_target) if primary_target else None
    if not isinstance(player_result, dict):
        player_result = next(
            (value for value in players.values() if isinstance(value, dict)),
            None,
        )
    nested_meta = player_result.get("match_meta") if isinstance(player_result, dict) else None
    return nested_meta if isinstance(nested_meta, dict) else {}


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


class DemoDB:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        # init_db 末尾根据 PRAGMA 设置：无 content_md5 列的旧库则全流程走旧逻辑
        self.ingest_md5_supported: bool = False

    async def init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS demo_files (
                    id        INTEGER PRIMARY KEY AUTOINCREMENT,
                    path      TEXT UNIQUE NOT NULL,
                    filename  TEXT NOT NULL,
                    file_size INTEGER,
                    map_name TEXT,
                    total_rounds INTEGER,
                    team_a_score INTEGER,
                    team_b_score INTEGER,
                    team_a_name TEXT,
                    team_b_name TEXT,
                    duration_mins REAL,
                    match_date TEXT,
                    status    TEXT NOT NULL DEFAULT 'pending',
                    added_at  TEXT NOT NULL,
                    parsed_at TEXT,
                    error_msg TEXT,
                    display_name TEXT,
                    source TEXT,
                    watch_root TEXT,
                    remark TEXT,
                    has_player_keyboard_input INTEGER
                )
                """,
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS match_results (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    demo_path    TEXT NOT NULL,
                    result_json  TEXT NOT NULL,
                    created_at   TEXT NOT NULL
                )
                """,
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_match_results_demo_path ON match_results(demo_path)",
            )
            # Keep compact list metadata in a separate table.  Appending these
            # columns after result_json would still make SQLite traverse the
            # large row's overflow chain to reach them.
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS demo_result_summaries (
                    demo_path TEXT PRIMARY KEY NOT NULL,
                    clip_count INTEGER NOT NULL DEFAULT 0,
                    primary_target TEXT,
                    analyzed_targets_json TEXT NOT NULL DEFAULT '[]',
                    analysis_index_json TEXT,
                    four_k_count INTEGER NOT NULL DEFAULT 0,
                    five_k_count INTEGER NOT NULL DEFAULT 0,
                    result_created_at TEXT NOT NULL,
                    summary_version INTEGER NOT NULL
                )
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS demo_timeline_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    demo_path TEXT NOT NULL,
                    target_player TEXT NOT NULL,
                    event_id TEXT NOT NULL,
                    round_number INTEGER NOT NULL,
                    tick INTEGER NOT NULL,
                    record_type TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    event_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(demo_path, target_player, event_id)
                )
                """
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_dte_demo ON demo_timeline_events(demo_path)",
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_dte_demo_player ON demo_timeline_events(demo_path, target_player)",
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_dte_tick ON demo_timeline_events(demo_path, tick)",
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS zip_extract_state (
                    zip_path   TEXT PRIMARY KEY NOT NULL,
                    mtime_ns   INTEGER NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    updated_at TEXT NOT NULL,
                    zip_md5    TEXT
                )
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    id TEXT PRIMARY KEY NOT NULL,
                    applied_at TEXT NOT NULL
                )
                """
            )
            # Scan blocklist is retired: delete-from-library always allows
            # rediscovery on the next scan; stale pending rows are purged by
            # purge_stale_pending_demos instead.
            cur_drop = await conn.execute(
                "SELECT 1 FROM schema_migrations WHERE id = ? LIMIT 1",
                ("drop_scan_blocklist_v1",),
            )
            if await cur_drop.fetchone() is None:
                await conn.execute("DROP TABLE IF EXISTS demo_scan_blocklist")
                await conn.execute(
                    "INSERT INTO schema_migrations(id, applied_at) VALUES (?, ?)",
                    ("drop_scan_blocklist_v1", utc_now_iso()),
                )
                logger.info("Dropped demo_scan_blocklist (migration drop_scan_blocklist_v1)")
            # Legacy one-shot clear; keep the marker so older DBs stay marked.
            cur_mig = await conn.execute(
                "SELECT 1 FROM schema_migrations WHERE id = ? LIMIT 1",
                ("clear_scan_blocklist_v1",),
            )
            if await cur_mig.fetchone() is None:
                await conn.execute(
                    "INSERT INTO schema_migrations(id, applied_at) VALUES (?, ?)",
                    ("clear_scan_blocklist_v1", utc_now_iso()),
                )
            await conn.commit()

            cur = await conn.execute("PRAGMA table_info(demo_files)")
            cols = {str(r[1]) for r in await cur.fetchall()}
            alter_stmts: list[str] = []
            if "map_name" not in cols:
                alter_stmts.append("ALTER TABLE demo_files ADD COLUMN map_name TEXT")
            if "total_rounds" not in cols:
                alter_stmts.append("ALTER TABLE demo_files ADD COLUMN total_rounds INTEGER")
            if "team_a_score" not in cols:
                alter_stmts.append("ALTER TABLE demo_files ADD COLUMN team_a_score INTEGER")
            if "team_b_score" not in cols:
                alter_stmts.append("ALTER TABLE demo_files ADD COLUMN team_b_score INTEGER")
            if "duration_mins" not in cols:
                alter_stmts.append("ALTER TABLE demo_files ADD COLUMN duration_mins REAL")
            if "match_date" not in cols:
                alter_stmts.append("ALTER TABLE demo_files ADD COLUMN match_date TEXT")
            if "display_name" not in cols:
                alter_stmts.append("ALTER TABLE demo_files ADD COLUMN display_name TEXT")
            if "team_a_name" not in cols:
                alter_stmts.append("ALTER TABLE demo_files ADD COLUMN team_a_name TEXT")
            if "team_b_name" not in cols:
                alter_stmts.append("ALTER TABLE demo_files ADD COLUMN team_b_name TEXT")
            if "source" not in cols:
                alter_stmts.append("ALTER TABLE demo_files ADD COLUMN source TEXT")
            if "watch_root" not in cols:
                alter_stmts.append("ALTER TABLE demo_files ADD COLUMN watch_root TEXT")
            if "remark" not in cols:
                alter_stmts.append("ALTER TABLE demo_files ADD COLUMN remark TEXT")
            if "content_md5" not in cols:
                alter_stmts.append("ALTER TABLE demo_files ADD COLUMN content_md5 TEXT")
            if "origin_zip" not in cols:
                alter_stmts.append("ALTER TABLE demo_files ADD COLUMN origin_zip TEXT")
            if "cached_path" not in cols:
                alter_stmts.append("ALTER TABLE demo_files ADD COLUMN cached_path TEXT")
            if "cached_source_md5" not in cols:
                alter_stmts.append("ALTER TABLE demo_files ADD COLUMN cached_source_md5 TEXT")
            if "has_player_keyboard_input" not in cols:
                alter_stmts.append(
                    "ALTER TABLE demo_files ADD COLUMN has_player_keyboard_input INTEGER"
                )
            for stmt in alter_stmts:
                await conn.execute(stmt)
            cur_summary = await conn.execute("PRAGMA table_info(demo_result_summaries)")
            summary_cols = {str(r[1]) for r in await cur_summary.fetchall()}
            if "analysis_index_json" not in summary_cols:
                # Populate v2 rows on first selection, not by decoding the entire library at startup.
                await conn.execute("ALTER TABLE demo_result_summaries ADD COLUMN analysis_index_json TEXT")
            if "analyzed_targets_json" not in summary_cols:
                await conn.execute(
                    "ALTER TABLE demo_result_summaries ADD COLUMN analyzed_targets_json TEXT NOT NULL DEFAULT '[]'"
                )
            if "four_k_count" not in summary_cols:
                await conn.execute(
                    "ALTER TABLE demo_result_summaries ADD COLUMN four_k_count INTEGER NOT NULL DEFAULT 0"
                )
            if "five_k_count" not in summary_cols:
                await conn.execute(
                    "ALTER TABLE demo_result_summaries ADD COLUMN five_k_count INTEGER NOT NULL DEFAULT 0"
                )
            # Persist the schema first so a large legacy backfill can commit in
            # bounded, restart-safe batches instead of holding one write
            # transaction for the entire application startup.
            await conn.commit()
            await self._backfill_result_summaries(conn)
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_demo_files_content_md5 ON demo_files(content_md5)",
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_demo_files_cached_path ON demo_files(cached_path)",
            )
            # The pending-ingest picker compares candidate rows by path,
            # filename and content hash.  The default UNIQUE(path) index uses
            # binary collation, so it cannot serve the case-insensitive path
            # comparison used by that query.
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_demo_files_status_id ON demo_files(status, id)",
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_demo_files_status_added_at_id "
                "ON demo_files(status, added_at DESC, id DESC)",
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_demo_files_library_sort ON demo_files("
                + self._LIBRARY_STATUS_TIER.format(prefix="") + ", "
                + self._ADDED_TIME.format(prefix="") + " DESC, id DESC)",
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_demo_files_path_nocase ON demo_files(path COLLATE NOCASE)",
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_demo_files_filename_nocase ON demo_files(filename COLLATE NOCASE)",
            )
            cur_z = await conn.execute("PRAGMA table_info(zip_extract_state)")
            zcols = {str(r[1]) for r in await cur_z.fetchall()}
            if "zip_md5" not in zcols:
                await conn.execute("ALTER TABLE zip_extract_state ADD COLUMN zip_md5 TEXT")
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS demo_player_stats (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    demo_id INTEGER NOT NULL,
                    demo_path TEXT NOT NULL,
                    steam_id64 TEXT,
                    steam_id TEXT,
                    account_id TEXT,
                    user_id TEXT,
                    player_name TEXT NOT NULL,
                    normalized_name TEXT,
                    team_name TEXT,
                    team_number INTEGER,
                    player_color TEXT,
                    kills INTEGER DEFAULT 0,
                    deaths INTEGER DEFAULT 0,
                    assists INTEGER DEFAULT 0,
                    kd REAL DEFAULT 0,
                    indexed_at TEXT NOT NULL
                )
                """
            )
            cur_players = await conn.execute("PRAGMA table_info(demo_player_stats)")
            player_cols = {str(r[1]) for r in await cur_players.fetchall()}
            if "player_color" not in player_cols:
                await conn.execute("ALTER TABLE demo_player_stats ADD COLUMN player_color TEXT")
            if "user_id" not in player_cols:
                await conn.execute("ALTER TABLE demo_player_stats ADD COLUMN user_id TEXT")
                # Older builds stored parser spectator slots in account_id.
                # Preserve that mixed legacy value before normalizing the true
                # Steam account ID. Perfect World rows often have no Steam ID,
                # so clearing account_id without this copy would lose their
                # only stable parser identifier.
                await conn.execute(
                    """
                    UPDATE demo_player_stats
                    SET user_id = account_id
                    WHERE user_id IS NULL AND account_id IS NOT NULL
                    """
                )
                await conn.execute(
                    """
                    UPDATE demo_player_stats
                    SET account_id = CASE
                        WHEN steam_id64 IS NOT NULL
                         AND length(steam_id64) >= 15
                         AND steam_id64 NOT GLOB '*[^0-9]*'
                         AND CAST(steam_id64 AS INTEGER) >= ?
                        THEN CAST(CAST(steam_id64 AS INTEGER) - ? AS TEXT)
                        ELSE NULL
                    END
                    """,
                    (_STEAM_ID64_ACCOUNT_BASE, _STEAM_ID64_ACCOUNT_BASE),
                )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_demo_player_stats_demo_id ON demo_player_stats(demo_id)"
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_demo_player_stats_demo_path ON demo_player_stats(demo_path)"
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_demo_player_stats_player_name ON demo_player_stats(normalized_name)"
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_demo_player_stats_steam_id64 ON demo_player_stats(steam_id64)"
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_demo_player_stats_kills ON demo_player_stats(kills)"
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_demo_player_stats_kd ON demo_player_stats(kd)"
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS demo_roster_cache (
                    demo_id INTEGER PRIMARY KEY,
                    demo_path TEXT NOT NULL,
                    cache_version INTEGER NOT NULL,
                    source_content_md5 TEXT,
                    source_file_size INTEGER,
                    source_mtime_ns INTEGER,
                    state TEXT NOT NULL,
                    row_count INTEGER NOT NULL DEFAULT 0,
                    error_msg TEXT,
                    updated_at TEXT NOT NULL
                )
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS demo_custom_skin_plans (
                    demo_path TEXT NOT NULL,
                    steamid TEXT NOT NULL,
                    plan_json TEXT NOT NULL,
                    output_sha256 TEXT,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (demo_path, steamid)
                )
                """
            )
            await conn.execute(
                "UPDATE demo_files SET status = 'done' WHERE lower(status) = 'parsed'"
            )
            await conn.commit()
        async with aiosqlite.connect(self.db_path) as conn2:
            cur_fc = await conn2.execute("PRAGMA table_info(demo_files)")
            fin_cols = {str(r[1]) for r in await cur_fc.fetchall()}
        self.ingest_md5_supported = "content_md5" in fin_cols

    @staticmethod
    async def _backfill_result_summaries(conn: aiosqlite.Connection) -> None:
        """Populate compact summaries once for result rows created by older builds."""
        await conn.execute(
            """
            DELETE FROM demo_result_summaries
            WHERE NOT EXISTS (
                SELECT 1 FROM match_results r
                WHERE r.demo_path = demo_result_summaries.demo_path
            )
            """
        )
        candidates_cur = await conn.execute(
            """
            SELECT r.id, r.demo_path, r.created_at
            FROM match_results r
            LEFT JOIN demo_result_summaries s ON s.demo_path = r.demo_path
            WHERE r.id = (
                SELECT MAX(r_latest.id)
                FROM match_results r_latest
                WHERE r_latest.demo_path = r.demo_path
            )
              AND (s.demo_path IS NULL OR s.summary_version < ?)
            ORDER BY r.id
            """,
            (_RESULT_SUMMARY_VERSION,),
        )
        # Candidate metadata is small; fetch each large JSON payload separately
        # so only one legacy result blob is resident at a time.
        candidates = await candidates_cur.fetchall()
        for index, (result_id, demo_path, result_created_at) in enumerate(candidates, start=1):
            payload_cur = await conn.execute(
                "SELECT result_json FROM match_results WHERE id = ?",
                (int(result_id),),
            )
            payload_row = await payload_cur.fetchone()
            raw = payload_row[0] if payload_row else None
            parsed: dict[str, Any] | None = None
            try:
                candidate = json.loads(str(raw))
                if not isinstance(candidate, dict):
                    raise ValueError("result_json is not an object")
                parsed = candidate
                (
                    clip_count,
                    primary_target,
                    analyzed_targets,
                    four_k_count,
                    five_k_count,
                ) = _summarize_result(parsed)
            except (TypeError, ValueError) as exc:
                logger.warning(
                    "Cannot summarize legacy match result path=%s: %s",
                    demo_path,
                    exc,
                )
                clip_count, primary_target = 0, None
                analyzed_targets, four_k_count, five_k_count = [], 0, 0
            await conn.execute(
                """
                INSERT INTO demo_result_summaries(
                    demo_path, clip_count, primary_target,
                    analyzed_targets_json, four_k_count, five_k_count,
                    result_created_at, summary_version, analysis_index_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(demo_path) DO UPDATE SET
                    analysis_index_json = excluded.analysis_index_json,
                    clip_count = excluded.clip_count,
                    primary_target = excluded.primary_target,
                    analyzed_targets_json = excluded.analyzed_targets_json,
                    four_k_count = excluded.four_k_count,
                    five_k_count = excluded.five_k_count,
                    result_created_at = excluded.result_created_at,
                    summary_version = excluded.summary_version
                """,
                (
                    str(demo_path),
                    clip_count,
                    primary_target,
                    json.dumps(analyzed_targets, ensure_ascii=False),
                    four_k_count,
                    five_k_count,
                    str(result_created_at),
                    _RESULT_SUMMARY_VERSION,
                    _analysis_index(parsed) if parsed is not None else None,
                ),
            )
            if parsed is not None:
                await DemoDB._fill_missing_demo_meta_from_result(
                    conn,
                    str(demo_path),
                    parsed,
                    primary_target,
                )
            if index % _RESULT_SUMMARY_BACKFILL_BATCH == 0:
                await conn.commit()
        await conn.commit()

    @staticmethod
    async def _fill_missing_demo_meta_from_result(
        conn: aiosqlite.Connection,
        demo_path: str,
        result: dict[str, Any],
        primary_target: str | None,
    ) -> None:
        """Preserve legacy list metadata without keeping result_json on the hot path."""
        meta = _result_match_meta(result, primary_target)
        if not meta:
            return

        def value(key: str) -> Any:
            raw = meta.get(key)
            return None if raw is None or raw == "" else raw

        await conn.execute(
            """
            UPDATE demo_files
            SET map_name = COALESCE(NULLIF(map_name, ''), ?),
                total_rounds = COALESCE(total_rounds, ?),
                team_a_score = COALESCE(team_a_score, ?),
                team_b_score = COALESCE(team_b_score, ?),
                team_a_name = COALESCE(NULLIF(team_a_name, ''), ?),
                team_b_name = COALESCE(NULLIF(team_b_name, ''), ?),
                duration_mins = COALESCE(duration_mins, ?),
                match_date = COALESCE(NULLIF(match_date, ''), ?)
            WHERE path = ?
            """,
            (
                value("map_name"),
                value("total_rounds"),
                value("team_a_score"),
                value("team_b_score"),
                value("team_a_name"),
                value("team_b_name"),
                value("duration_mins"),
                value("match_date"),
                demo_path,
            ),
        )

    async def add_demo(
        self,
        path: str,
        file_size: int | None = None,
        source: str | None = None,
        status: str = "pending",
        added_at: str | None = None,
        content_md5: str | None = None,
        origin_zip: str | None = None,
        watch_root: str | None = None,
    ) -> tuple[int, bool]:
        """返回 (id, inserted)。path 已存在时 inserted=False，调用方应跳过后续轻量解析以加速扫描。"""
        p = Path(path)
        final_added_at = added_at or utc_now_iso()
        async with aiosqlite.connect(self.db_path) as conn:
            if self.ingest_md5_supported:
                cur = await conn.execute(
                    """
                    INSERT OR IGNORE INTO demo_files(path, filename, file_size, status, added_at, source, content_md5, origin_zip, watch_root)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (str(p), p.name, file_size, status, final_added_at, source, content_md5, origin_zip, watch_root),
                )
            else:
                cur = await conn.execute(
                    """
                    INSERT OR IGNORE INTO demo_files(path, filename, file_size, status, added_at, source, watch_root)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (str(p), p.name, file_size, status, final_added_at, source, watch_root),
                )
            await conn.commit()
            if cur.rowcount == 0:
                if watch_root:
                    await conn.execute(
                        "UPDATE demo_files SET watch_root = COALESCE(watch_root, ?) WHERE path = ?",
                        (watch_root, str(p)),
                    )
                    await conn.commit()
                existing = await conn.execute("SELECT id FROM demo_files WHERE path = ?", (str(p),))
                row = await existing.fetchone()
                if not row:
                    raise RuntimeError(f"Failed to fetch existing demo row for {path}")
                return int(row[0]), False
            return int(cur.lastrowid), True

    async def content_md5_exists(self, md5_hex: str) -> bool:
        if not md5_hex or not self.ingest_md5_supported:
            return False
        async with aiosqlite.connect(self.db_path) as conn:
            cur = await conn.execute(
                "SELECT 1 FROM demo_files WHERE content_md5 = ? LIMIT 1",
                (md5_hex,),
            )
            row = await cur.fetchone()
        return row is not None

    async def update_demo_content_md5(
        self,
        demo_path: str,
        content_md5: str,
    ) -> bool:
        """Overwrite ``content_md5`` for ``demo_path`` (working-copy fingerprint)."""
        if not self.ingest_md5_supported or not content_md5:
            return False
        digest = str(content_md5).strip().lower()
        if not digest:
            return False
        async with aiosqlite.connect(self.db_path) as conn:
            cur = await conn.execute(
                "UPDATE demo_files SET content_md5 = ? WHERE path = ?",
                (digest, demo_path),
            )
            await conn.commit()
        return cur.rowcount > 0

    async def update_demo_content_md5_if_absent(
        self,
        demo_path: str,
        content_md5: str,
        origin_zip: str | None = None,
    ) -> bool:
        """若该行尚无 content_md5，则写入（并可补 origin_zip）；已有则不动。"""
        if not self.ingest_md5_supported or not content_md5:
            return False
        async with aiosqlite.connect(self.db_path) as conn:
            if origin_zip:
                cur = await conn.execute(
                    """
                    UPDATE demo_files
                    SET content_md5 = ?, origin_zip = COALESCE(origin_zip, ?)
                    WHERE path = ? AND (content_md5 IS NULL OR trim(content_md5) = '')
                    """,
                    (content_md5, origin_zip, demo_path),
                )
            else:
                cur = await conn.execute(
                    """
                    UPDATE demo_files SET content_md5 = ?
                    WHERE path = ? AND (content_md5 IS NULL OR trim(content_md5) = '')
                    """,
                    (content_md5, demo_path),
                )
            await conn.commit()
        return cur.rowcount > 0

    async def update_status(
        self,
        demo_path: str,
        status: str,
        *,
        error_msg: str | None = None,
        parsed_at: str | None = None,
        _conn: aiosqlite.Connection | None = None,
    ) -> None:
        if _conn is None:
            async with aiosqlite.connect(self.db_path) as conn:
                await self.update_status(
                    demo_path,
                    status,
                    error_msg=error_msg,
                    parsed_at=parsed_at,
                    _conn=conn,
                )
                await conn.commit()
            return
        await _conn.execute(
            """
            UPDATE demo_files
            SET status = ?, error_msg = ?, parsed_at = ?
            WHERE path = ?
            """,
            (status, error_msg, parsed_at, demo_path),
        )

    async def update_lightweight_meta(
        self,
        demo_path: str,
        meta: dict[str, Any],
        source: str | None = None,
        *,
        _conn: aiosqlite.Connection | None = None,
    ) -> None:
        if _conn is None:
            async with aiosqlite.connect(self.db_path) as conn:
                await self.update_lightweight_meta(
                    demo_path,
                    meta,
                    source,
                    _conn=conn,
                )
                await conn.commit()
            return
        if source:
            await _conn.execute(
                """
                UPDATE demo_files
                SET map_name = ?,
                    total_rounds = ?,
                    team_a_score = ?,
                    team_b_score = ?,
                    team_a_name = ?,
                    team_b_name = ?,
                    duration_mins = ?,
                    match_date = ?,
                    source = ?
                WHERE path = ?
                """,
                (
                    meta.get("map_name"),
                    meta.get("total_rounds"),
                    meta.get("team_a_score"),
                    meta.get("team_b_score"),
                    meta.get("team_a_name"),
                    meta.get("team_b_name"),
                    meta.get("duration_mins"),
                    meta.get("match_date"),
                    source,
                    demo_path,
                ),
            )
        else:
            await _conn.execute(
                """
                UPDATE demo_files
                SET map_name = ?,
                    total_rounds = ?,
                    team_a_score = ?,
                    team_b_score = ?,
                    team_a_name = ?,
                    team_b_name = ?,
                    duration_mins = ?,
                    match_date = ?
                WHERE path = ?
                """,
                (
                    meta.get("map_name"),
                    meta.get("total_rounds"),
                    meta.get("team_a_score"),
                    meta.get("team_b_score"),
                    meta.get("team_a_name"),
                    meta.get("team_b_name"),
                    meta.get("duration_mins"),
                    meta.get("match_date"),
                    demo_path,
                ),
            )

    async def _replace_timeline_events_in_connection(
        self,
        conn: aiosqlite.Connection,
        demo_path: str,
        target_player: str,
        result: dict[str, Any],
        *,
        created_at: str,
    ) -> None:
        """Replace one player's timeline inside the caller's transaction."""
        tp = str(target_player or "").strip()
        rt = result.get("round_timeline")
        await conn.execute(
            "DELETE FROM demo_timeline_events WHERE demo_path = ? AND target_player = ?",
            (demo_path, tp),
        )
        if not tp or not isinstance(rt, list):
            return
        rows: list[tuple[Any, ...]] = []
        for bucket in rt:
            if not isinstance(bucket, dict):
                continue
            try:
                rn = int(bucket.get("round_number") or 0)
            except (TypeError, ValueError):
                rn = 0
            htags = bucket.get("highlight_tags")
            if rn >= 1 and isinstance(htags, list) and any(str(x).strip() for x in htags):
                clean_ht = [str(x).strip() for x in htags if str(x).strip()]
                rows.append(
                    (
                        demo_path,
                        tp,
                        f"hr{rn}-highlight",
                        rn,
                        -1,
                        "highlight_round",
                        json.dumps(clean_ht, ensure_ascii=False),
                        json.dumps(
                            {"round_number": rn, "highlight_tags": clean_ht},
                            ensure_ascii=False,
                        ),
                        created_at,
                    ),
                )
            for ev in bucket.get("events") or []:
                if not isinstance(ev, dict):
                    continue
                typ = str(ev.get("type") or "").strip()
                if typ not in ("kill", "death", "assist_only"):
                    continue
                eid = str(ev.get("id") or "").strip()
                if not eid:
                    continue
                try:
                    tick = int(ev.get("tick") or 0)
                except (TypeError, ValueError):
                    tick = 0
                rows.append(
                    (
                        demo_path,
                        tp,
                        eid,
                        rn,
                        tick,
                        typ,
                        "[]",
                        json.dumps(
                            {key: value for key, value in ev.items() if key != "tags"},
                            ensure_ascii=False,
                        ),
                        created_at,
                    ),
                )
        if rows:
            await conn.executemany(
                """
                INSERT INTO demo_timeline_events(
                    demo_path, target_player, event_id, round_number, tick,
                    record_type, tags_json, event_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )

    async def save_result(
        self,
        demo_path: str,
        result: dict[str, Any],
        *,
        timeline_results: dict[str, Any] | None = None,
    ) -> None:
        now = utc_now_iso()
        payload = await asyncio.to_thread(json.dumps, result, ensure_ascii=False, separators=(",", ":"))
        (
            clip_count,
            primary_target,
            analyzed_targets,
            four_k_count,
            five_k_count,
        ) = _summarize_result(result)
        has_keyboard_flag = "has_player_keyboard_input" in result
        raw_keyboard_flag = result.get("has_player_keyboard_input")
        keyboard_flag = (
            1 if raw_keyboard_flag is True
            else 0 if raw_keyboard_flag is False
            else None
        )
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute("DELETE FROM match_results WHERE demo_path = ?", (demo_path,))
            await conn.execute(
                """
                INSERT INTO match_results(demo_path, result_json, created_at)
                VALUES (?, ?, ?)
                """,
                (demo_path, payload, now),
            )
            await conn.execute(
                """
                INSERT INTO demo_result_summaries(
                    demo_path, clip_count, primary_target,
                    analyzed_targets_json, four_k_count, five_k_count,
                    result_created_at, summary_version, analysis_index_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(demo_path) DO UPDATE SET
                    analysis_index_json = excluded.analysis_index_json,
                    clip_count = excluded.clip_count,
                    primary_target = excluded.primary_target,
                    analyzed_targets_json = excluded.analyzed_targets_json,
                    four_k_count = excluded.four_k_count,
                    five_k_count = excluded.five_k_count,
                    result_created_at = excluded.result_created_at,
                    summary_version = excluded.summary_version
                """,
                (
                    demo_path,
                    clip_count,
                    primary_target,
                    json.dumps(analyzed_targets, ensure_ascii=False),
                    four_k_count,
                    five_k_count,
                    now,
                    _RESULT_SUMMARY_VERSION,
                    _analysis_index(result),
                ),
            )
            await self._fill_missing_demo_meta_from_result(
                conn,
                demo_path,
                result,
                primary_target,
            )
            if has_keyboard_flag:
                await conn.execute(
                    "UPDATE demo_files SET has_player_keyboard_input = ? WHERE path = ?",
                    (keyboard_flag, demo_path),
                )
            if timeline_results is not None:
                for target_player, player_result in timeline_results.items():
                    if isinstance(player_result, dict):
                        await self._replace_timeline_events_in_connection(
                            conn,
                            demo_path,
                            target_player,
                            player_result,
                            created_at=now,
                        )
            else:
                meta = result.get("match_meta")
                target_player = str(meta.get("target_player") or "").strip() if isinstance(meta, dict) else ""
                if not target_player:
                    target_player = str(result.get("auto_target_player") or "").strip()
                if target_player:
                    await self._replace_timeline_events_in_connection(
                        conn,
                        demo_path,
                        target_player,
                        result,
                        created_at=now,
                    )
            await conn.commit()

    async def replace_timeline_events(self, demo_path: str, target_player: str, result: dict[str, Any]) -> None:
        """按玩家写入时间线：击杀/死亡/助攻行 + 每回合高光标签行（先删后插）。"""
        now = utc_now_iso()
        async with aiosqlite.connect(self.db_path) as conn:
            await self._replace_timeline_events_in_connection(
                conn,
                demo_path,
                target_player,
                result,
                created_at=now,
            )
            await conn.commit()

    async def clear_result(self, demo_path: str) -> None:
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute("DELETE FROM match_results WHERE demo_path = ?", (demo_path,))
            await conn.execute("DELETE FROM demo_result_summaries WHERE demo_path = ?", (demo_path,))
            await conn.execute("DELETE FROM demo_timeline_events WHERE demo_path = ?", (demo_path,))
            await conn.execute(
                "UPDATE demo_files SET has_player_keyboard_input = NULL WHERE path = ?",
                (demo_path,),
            )
            await conn.commit()

    async def mark_player_keyboard_input_missing(self, demo_path: str) -> None:
        """Record that this demo cannot drive the in-game keyboard HUD."""
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute(
                "UPDATE demo_files SET has_player_keyboard_input = 0 WHERE path = ?",
                (demo_path,),
            )
            await conn.commit()

    async def find_by_filename(self, filename: str):
        """Return the demo_files row for the given filename, or None."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM demo_files WHERE filename = ? LIMIT 1", (filename,)
            ) as cur:
                row = await cur.fetchone()
        return dict(row) if row else None

    async def find_existing_filenames(self, filenames: Iterable[str]) -> set[str]:
        """Return all matching filenames with bounded SQLite parameter batches."""
        ordered = list(dict.fromkeys(str(value) for value in filenames if str(value)))
        if not ordered:
            return set()
        existing: set[str] = set()
        async with aiosqlite.connect(self.db_path) as db:
            for start in range(0, len(ordered), 500):
                chunk = ordered[start : start + 500]
                placeholders = ",".join("?" for _ in chunk)
                cur = await db.execute(
                    f"SELECT filename FROM demo_files WHERE filename IN ({placeholders})",
                    chunk,
                )
                existing.update(str(row[0]) for row in await cur.fetchall())
        return existing

    @staticmethod
    def _need_player_join(f: DemoListFilters) -> bool:
        if str(f.get("player_query") or "").strip() or str(f.get("steam_query") or "").strip():
            return True
        return any(
            f.get(key) is not None
            for key in ("min_kills", "max_deaths", "min_assists", "min_kd")
        )

    @staticmethod
    def _merge_demo_filters(
        *,
        name_query: str | None,
        filters: DemoListFilters | None,
    ) -> DemoListFilters:
        out: DemoListFilters = dict(filters or {})
        nq = (name_query or "").strip() or None
        if nq is not None:
            out["name_query"] = nq
        elif "name_query" not in out:
            out["name_query"] = None
        return out

    @staticmethod
    def _build_demo_filters_sql(f: DemoListFilters) -> tuple[str, list[Any], bool]:
        """返回 ``(where_sql, params, need_player_join)``；``where_sql`` 以 ``WHERE 1=1`` 开头。

        主库列表始终排除 ``status='pending'``（待入库 staging，仅 ``GET /api/demos/discovered`` 展示）。
        """
        params: list[Any] = []
        parts: list[str] = ["WHERE 1=1", "d.status != 'pending'"]
        nq = f.get("name_query")
        if isinstance(nq, str) and nq.strip():
            s = nq.strip()
            parts.append(
                "(instr(lower(d.filename), lower(?)) > 0 OR instr(lower(ifnull(d.display_name, '')), lower(?)) > 0)"
            )
            params.extend([s, s])
        map_names_list = f.get("map_names")
        if isinstance(map_names_list, list) and map_names_list:
            mns_clean = [str(x).strip() for x in map_names_list if str(x).strip()]
            if mns_clean:
                ph = ",".join("?" * len(mns_clean))
                parts.append(f"d.map_name IN ({ph})")
                params.extend(mns_clean)
        else:
            map_name = f.get("map_name")
            if isinstance(map_name, str) and map_name.strip():
                parts.append("d.map_name = ?")
                params.append(map_name.strip())
        statuses_list = f.get("statuses")
        if isinstance(statuses_list, list) and statuses_list:
            sts_clean = [str(x).strip() for x in statuses_list if str(x).strip()]
            if sts_clean:
                ph = ",".join("?" * len(sts_clean))
                parts.append(f"d.status IN ({ph})")
                params.extend(sts_clean)
        else:
            status = f.get("status")
            if isinstance(status, str) and status.strip():
                parts.append("d.status = ?")
                params.append(status.strip())
        for key, column, operator, caster in (
            ("rounds_min", "d.total_rounds", ">=", int),
            ("rounds_max", "d.total_rounds", "<=", int),
            ("duration_min", "d.duration_mins", ">=", float),
            ("duration_max", "d.duration_mins", "<=", float),
        ):
            if f.get(key) is None:
                continue
            try:
                parts.append(f"{column} {operator} ?")
                params.append(caster(f[key]))
            except (TypeError, ValueError):
                pass
        date_expr = "julianday(COALESCE(NULLIF(d.match_date, ''), NULLIF(d.parsed_at, ''), d.added_at))"
        date_from = str(f.get("date_from") or "").strip()
        if date_from:
            parts.append(f"{date_expr} >= julianday(?)")
            params.append(date_from)
        date_to = str(f.get("date_to") or "").strip()
        if date_to:
            is_date_only = False
            if len(date_to) == 10:
                try:
                    datetime.strptime(date_to, "%Y-%m-%d")
                    is_date_only = True
                except ValueError:
                    pass
            if is_date_only:
                parts.append(f"{date_expr} < julianday(?, '+1 day')")
            else:
                parts.append(f"{date_expr} <= julianday(?)")
            params.append(date_to)
        need_ps = DemoDB._need_player_join(f)
        if need_ps:
            ps_parts: list[str] = []
            pq = str(f.get("player_query") or "").strip()
            if pq:
                parts.append(
                    "(instr(lower(ifnull(ps.player_name, '')), lower(?)) > 0 "
                    "OR instr(lower(ifnull(ps.normalized_name, '')), lower(?)) > 0)"
                )
                params.append(pq)
                params.append(pq)
            sq = str(f.get("steam_query") or "").strip()
            if sq:
                parts.append(
                    "(instr(ifnull(ps.steam_id64, ''), ?) > 0 "
                    "OR instr(ifnull(ps.steam_id, ''), ?) > 0 "
                    "OR instr(ifnull(ps.account_id, ''), ?) > 0)"
                )
                params.extend([sq, sq, sq])
            if f.get("min_kills") is not None:
                try:
                    ps_parts.append("ps.kills >= ?")
                    params.append(int(f["min_kills"]))
                except (TypeError, ValueError):
                    pass
            if f.get("max_deaths") is not None:
                try:
                    ps_parts.append("ps.deaths <= ?")
                    params.append(int(f["max_deaths"]))
                except (TypeError, ValueError):
                    pass
            if f.get("min_assists") is not None:
                try:
                    ps_parts.append("ps.assists >= ?")
                    params.append(int(f["min_assists"]))
                except (TypeError, ValueError):
                    pass
            if f.get("min_kd") is not None:
                try:
                    ps_parts.append("ps.kd >= ?")
                    params.append(float(f["min_kd"]))
                except (TypeError, ValueError):
                    pass
            if ps_parts:
                parts.append("(" + " AND ".join(ps_parts) + ")")
        tail = parts[1:]
        if tail:
            where_sql = "WHERE 1=1 AND " + " AND ".join(tail)
        else:
            where_sql = "WHERE 1=1"
        return where_sql, params, need_ps

    _LIST_SELECT = """
        SELECT DISTINCT d.id, d.path, d.filename, d.display_name, d.file_size, d.status, d.added_at, d.parsed_at, d.error_msg,
               d.map_name, d.total_rounds, d.team_a_score, d.team_b_score, d.team_a_name, d.team_b_name, d.duration_mins, d.match_date, d.source, d.remark,
               d.content_md5, d.origin_zip, d.cached_path, d.has_player_keyboard_input,
               r.result_json, r.created_at AS result_created_at
        """

    _COMPACT_LIST_SELECT = """
        SELECT DISTINCT d.id, d.path, d.filename, d.display_name, d.file_size, d.status, d.added_at, d.parsed_at, d.error_msg,
               d.map_name, d.total_rounds, d.team_a_score, d.team_b_score, d.team_a_name, d.team_b_name, d.duration_mins, d.match_date, d.source, d.remark,
               d.content_md5, d.origin_zip, d.cached_path, d.has_player_keyboard_input,
               CASE WHEN rs.demo_path IS NULL THEN 0 ELSE 1 END AS has_result,
               COALESCE(rs.clip_count, 0) AS clip_count,
               rs.primary_target,
               COALESCE(rs.analyzed_targets_json, '[]') AS analyzed_targets_json,
               COALESCE(rs.four_k_count, 0) AS four_k_count,
               COALESCE(rs.five_k_count, 0) AS five_k_count,
               rs.result_created_at
        """

    _PLAYER_LIST_SELECT = """
        SELECT demo_id,
               player_name AS name,
               player_name,
               steam_id64,
               COALESCE(steam_id64, steam_id) AS steamid64,
               steam_id,
               account_id,
               user_id,
               team_number,
               team_number AS team,
               team_name,
               player_color,
               kills,
               deaths,
               assists,
               kd
        FROM demo_player_stats
        """

    # 主库列表：待高光解析(loaded)置顶，其次 parsing / error，已解析 done 靠后；同档仍按 id 从新到旧
    _LIST_ORDER_BY = (
        "ORDER BY CASE lower(ifnull(d.status, '')) "
        "WHEN 'loaded' THEN 0 "
        "WHEN 'parsing' THEN 1 "
        "WHEN 'error' THEN 2 "
        "WHEN 'done' THEN 3 "
        "ELSE 4 END ASC, d.id DESC"
    )

    # Recommended library order keeps failed demos first and completed demos last.
    _LIBRARY_STATUS_TIER = (
        "CASE lower({prefix}status) WHEN 'error' THEN 0 "
        "WHEN 'done' THEN 2 WHEN 'parsed' THEN 2 ELSE 1 END"
    )
    _ADDED_TIME = "julianday({prefix}added_at)"

    @classmethod
    def _compact_order_by(cls, key: DemoListSort | None, direction: Literal["asc", "desc"]) -> str:
        if key is None:
            return cls._LIST_ORDER_BY
        column = {
            "library": cls._LIBRARY_STATUS_TIER.format(prefix="d.") + " ASC, " + cls._ADDED_TIME.format(prefix="d."),
            "date": cls._ADDED_TIME.format(prefix="d."),
            "size": "coalesce(d.file_size, 0)",
            "duration": "coalesce(d.duration_mins, 0)",
            "rounds": "coalesce(d.total_rounds, -1)",
            "map": "library_text_sort_key(d.map_name)",
            "filename": "library_text_sort_key(d.filename)",
        }[key]
        order = {"asc": "ASC", "desc": "DESC"}[direction]
        return f"ORDER BY {column} {order}, d.id DESC"

    async def replace_demo_player_stats(
        self,
        demo_id: int,
        demo_path: str,
        players: list[dict[str, Any]],
        *,
        _conn: aiosqlite.Connection | None = None,
    ) -> None:
        now = utc_now_iso()
        rows: list[tuple[Any, ...]] = []
        for p in players:
            name = (
                p.get("name")
                or p.get("player_name")
                or p.get("nickname")
                or p.get("persona_name")
                or "Unknown"
            )
            name = str(name).strip() or "Unknown"
            raw_sid64 = p.get("steam_id64") or p.get("steamid64") or p.get("xuid")
            raw_sid = p.get("steam_id") or p.get("steamid")
            if raw_sid64 is None and raw_sid is not None:
                raw_sid64 = raw_sid
            steam_id64: str | None = None
            steam_id: str | None = None
            if raw_sid64 is not None:
                s = str(raw_sid64).strip()
                if s.isdigit() and len(s) >= 15:
                    steam_id64 = s
                else:
                    steam_id = s
            if raw_sid is not None and steam_id is None:
                s2 = str(raw_sid).strip()
                if s2 and s2 != steam_id64:
                    steam_id = s2
            account_id = p.get("account_id")
            if account_id is None and steam_id64 is not None:
                try:
                    derived_account_id = int(steam_id64) - _STEAM_ID64_ACCOUNT_BASE
                    if derived_account_id >= 0:
                        account_id = derived_account_id
                except (TypeError, ValueError):
                    pass
            account_s = str(account_id).strip() if account_id is not None else None
            user_id = p.get("user_id")
            user_id_s = str(user_id).strip() if user_id is not None else None
            try:
                kills = int(p.get("kills") or p.get("k") or 0)
            except (TypeError, ValueError):
                kills = 0
            try:
                deaths = int(p.get("deaths") or p.get("d") or 0)
            except (TypeError, ValueError):
                deaths = 0
            try:
                assists = int(p.get("assists") or p.get("a") or 0)
            except (TypeError, ValueError):
                assists = 0
            kd = round(kills / max(deaths, 1), 3)
            norm = name.lower().strip()
            team_num = p.get("team_number")
            if team_num is None and p.get("team") is not None:
                try:
                    team_num = int(p["team"])
                except (TypeError, ValueError):
                    team_num = None
            team_name = p.get("team_name")
            team_name_s = str(team_name).strip() if team_name is not None else None
            player_color = str(p.get("player_color") or "").strip().lower() or None
            if player_color not in {None, "blue", "green", "yellow", "orange", "purple"}:
                player_color = None
            rows.append(
                (
                    demo_id,
                    str(demo_path),
                    steam_id64,
                    steam_id,
                    account_s,
                    user_id_s,
                    name,
                    norm or None,
                    team_name_s,
                    team_num,
                    player_color,
                    kills,
                    deaths,
                    assists,
                    kd,
                    now,
                ),
            )
        if _conn is None:
            async with aiosqlite.connect(self.db_path) as conn:
                await self.replace_demo_player_stats(
                    demo_id,
                    demo_path,
                    players,
                    _conn=conn,
                )
                await conn.commit()
            return
        await _conn.execute("DELETE FROM demo_player_stats WHERE demo_id = ?", (demo_id,))
        if rows:
            await _conn.executemany(
                """
                INSERT INTO demo_player_stats(
                    demo_id, demo_path, steam_id64, steam_id, account_id, user_id,
                    player_name, normalized_name, team_name, team_number,
                    player_color, kills, deaths, assists, kd, indexed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )

    async def list_demo_player_stats(self, demo_id: int) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(
                """
                SELECT id, demo_id, demo_path, steam_id64, steam_id, account_id, user_id, player_name, normalized_name,
                       team_name, team_number, player_color, kills, deaths, assists, kd, indexed_at
                FROM demo_player_stats
                WHERE demo_id = ?
                ORDER BY kills DESC, player_name ASC
                """,
                (demo_id,),
            )
            rws = await cur.fetchall()
        return [dict(r) for r in rws]

    async def get_demo_roster_cache(self, demo_id: int) -> Optional[dict[str, Any]]:
        """Return roster cache metadata together with the demo's current MD5."""
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(
                """
                SELECT c.demo_id, c.demo_path, c.cache_version,
                       c.source_content_md5, c.source_file_size, c.source_mtime_ns,
                       c.state, c.row_count, c.error_msg, c.updated_at,
                       d.content_md5 AS current_content_md5
                FROM demo_roster_cache c
                LEFT JOIN demo_files d ON d.id = c.demo_id
                WHERE c.demo_id = ?
                """,
                (demo_id,),
            )
            row = await cur.fetchone()
        return dict(row) if row else None

    async def save_demo_roster_cache(
        self,
        demo_id: int,
        demo_path: str,
        *,
        cache_version: int,
        source_file_size: int | None,
        source_mtime_ns: int | None,
        state: Literal["ready", "empty", "error"],
        row_count: int,
        error_msg: str | None = None,
        _conn: aiosqlite.Connection | None = None,
    ) -> None:
        """Persist the result of one roster parse, including negative results."""
        if _conn is None:
            async with aiosqlite.connect(self.db_path) as conn:
                await self.save_demo_roster_cache(
                    demo_id,
                    demo_path,
                    cache_version=cache_version,
                    source_file_size=source_file_size,
                    source_mtime_ns=source_mtime_ns,
                    state=state,
                    row_count=row_count,
                    error_msg=error_msg,
                    _conn=conn,
                )
                await conn.commit()
            return
        await _conn.execute(
            """
            INSERT INTO demo_roster_cache(
                demo_id, demo_path, cache_version, source_content_md5,
                source_file_size, source_mtime_ns, state, row_count,
                error_msg, updated_at
            ) VALUES (
                ?, ?, ?,
                (SELECT content_md5 FROM demo_files WHERE id = ?),
                ?, ?, ?, ?, ?, ?
            )
            ON CONFLICT(demo_id) DO UPDATE SET
                demo_path = excluded.demo_path,
                cache_version = excluded.cache_version,
                source_content_md5 = excluded.source_content_md5,
                source_file_size = excluded.source_file_size,
                source_mtime_ns = excluded.source_mtime_ns,
                state = excluded.state,
                row_count = excluded.row_count,
                error_msg = excluded.error_msg,
                updated_at = excluded.updated_at
            """,
            (
                demo_id,
                str(demo_path),
                int(cache_version),
                demo_id,
                source_file_size,
                source_mtime_ns,
                state,
                max(0, int(row_count)),
                error_msg,
                utc_now_iso(),
            ),
        )

    async def persist_demo_ingest(
        self,
        demo_id: int,
        demo_path: str,
        *,
        meta: dict[str, Any],
        source: str | None,
        players: list[dict[str, Any]],
        roster_demo_path: str,
        roster_cache_version: int,
        source_file_size: int | None,
        source_mtime_ns: int | None,
        parsed_at: str,
    ) -> None:
        """Atomically persist all lightweight ingest state in one transaction."""
        async with aiosqlite.connect(self.db_path) as conn:
            try:
                await self.update_lightweight_meta(
                    demo_path,
                    meta,
                    source,
                    _conn=conn,
                )
                await self.replace_demo_player_stats(
                    demo_id,
                    demo_path,
                    players,
                    _conn=conn,
                )
                await self.save_demo_roster_cache(
                    demo_id,
                    roster_demo_path,
                    cache_version=roster_cache_version,
                    source_file_size=source_file_size,
                    source_mtime_ns=source_mtime_ns,
                    state="ready" if players else "empty",
                    row_count=len(players),
                    _conn=conn,
                )
                await self.update_status(
                    demo_path,
                    "loaded",
                    error_msg=None,
                    parsed_at=parsed_at,
                    _conn=conn,
                )
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise

    async def invalidate_demo_roster_cache(
        self,
        demo_id: int,
        *,
        clear_rows: bool = False,
    ) -> None:
        """Invalidate roster metadata and optionally discard its materialized rows."""
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute("DELETE FROM demo_roster_cache WHERE demo_id = ?", (demo_id,))
            if clear_rows:
                await conn.execute("DELETE FROM demo_player_stats WHERE demo_id = ?", (demo_id,))
            await conn.commit()

    async def search_players(self, q: str, limit: int = 20) -> list[dict[str, Any]]:
        qq = (q or "").strip()
        if not qq:
            return []
        like = f"%{qq.lower()}%"
        cap = max(1, min(int(limit), 100))
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(
                """
                SELECT
                    MIN(player_name) AS player_name,
                    MAX(normalized_name) AS normalized_name,
                    steam_id64,
                    MAX(account_id) AS account_id,
                    COUNT(DISTINCT demo_id) AS demo_count,
                    MAX(indexed_at) AS last_seen_at
                FROM demo_player_stats
                WHERE instr(lower(ifnull(player_name, '')), lower(?)) > 0
                   OR instr(lower(ifnull(normalized_name, '')), lower(?)) > 0
                   OR ifnull(steam_id64, '') LIKE ?
                GROUP BY COALESCE(steam_id64, lower(player_name))
                ORDER BY demo_count DESC, last_seen_at DESC
                LIMIT ?
                """,
                (qq, qq, like, cap),
            )
            rws = await cur.fetchall()
        return [dict(r) for r in rws]

    async def list_demo_ids_missing_player_stats(self, limit: int) -> list[tuple[int, str]]:
        """返回尚未写入 ``demo_player_stats`` 的 demo，按 id 降序。``limit`` 为单次查询条数上限。"""
        lim = max(1, min(int(limit), 5000))
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(
                """
                SELECT d.id, d.path
                FROM demo_files d
                WHERE NOT EXISTS (SELECT 1 FROM demo_player_stats ps WHERE ps.demo_id = d.id)
                ORDER BY d.id DESC
                LIMIT ?
                """,
                (lim,),
            )
            rows = await cur.fetchall()
        return [(int(r["id"]), str(r["path"])) for r in rows]

    async def list_demo_ids_recent(self, limit: int) -> list[tuple[int, str]]:
        lim = max(1, min(int(limit), 500))
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(
                "SELECT id, path FROM demo_files ORDER BY id DESC LIMIT ?",
                (lim,),
            )
            rows = await cur.fetchall()
        return [(int(r["id"]), str(r["path"])) for r in rows]

    @classmethod
    async def _players_by_demo_id(
        cls,
        conn: aiosqlite.Connection,
        demo_ids: list[int],
    ) -> dict[int, list[dict[str, Any]]]:
        """Load roster rows in bounded IN queries instead of one query per demo."""
        normalized = list(dict.fromkeys(int(value) for value in demo_ids))
        grouped: dict[int, list[dict[str, Any]]] = {demo_id: [] for demo_id in normalized}
        for start in range(0, len(normalized), 500):
            chunk = normalized[start : start + 500]
            if not chunk:
                continue
            placeholders = ",".join("?" for _ in chunk)
            cur = await conn.execute(
                f"""
                {cls._PLAYER_LIST_SELECT}
                WHERE demo_id IN ({placeholders})
                ORDER BY demo_id, kills DESC, player_name ASC
                """,
                chunk,
            )
            for row in await cur.fetchall():
                item = dict(row)
                demo_id = int(item.pop("demo_id"))
                grouped.setdefault(demo_id, []).append(item)
        return grouped

    async def list_demos(
        self,
        limit: int = 200,
        offset: int = 0,
        *,
        name_query: str | None = None,
        filters: DemoListFilters | None = None,
    ) -> list[dict[str, Any]]:
        f = self._merge_demo_filters(name_query=name_query, filters=filters)
        where_sql, params, need_ps = self._build_demo_filters_sql(f)
        join_sql = ""
        if need_ps:
            join_sql = " JOIN demo_player_stats ps ON ps.demo_id = d.id "
        sql = (
            f"{self._LIST_SELECT} FROM demo_files d "
            f"LEFT JOIN match_results r ON r.demo_path = d.path {join_sql} {where_sql} "
            f"{self._LIST_ORDER_BY} LIMIT ? OFFSET ?"
        )
        params_ext = [*params, limit, offset]
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(sql, params_ext)
            rows = await cur.fetchall()
            out: list[dict[str, Any]] = []
            for row in rows:
                item = dict(row)
                raw = item.pop("result_json", None)
                item["result"] = json.loads(raw, object_hook=json_safe_item_id) if raw else None
                out.append(item)
            players_by_id = await self._players_by_demo_id(
                conn,
                [int(item["id"]) for item in out],
            )
            for item in out:
                item["players"] = players_by_id.get(int(item["id"]), [])
            return out

    async def list_demos_compact(
        self,
        limit: int = 200,
        offset: int = 0,
        *,
        name_query: str | None = None,
        filters: DemoListFilters | None = None,
        sort_key: DemoListSort | None = None,
        sort_dir: Literal["asc", "desc"] = "desc",
    ) -> list[dict[str, Any]]:
        """Return lightweight list rows without selecting or decoding result_json.

        The result summary is materialized by :meth:`save_result`, and all
        roster rows for the page are fetched in one additional query (or one
        per 500 demos for unusually large pages).
        """
        f = self._merge_demo_filters(name_query=name_query, filters=filters)
        where_sql, params, need_ps = self._build_demo_filters_sql(f)
        page_sql = " LIMIT ? OFFSET ?"
        order_by = self._compact_order_by(sort_key, sort_dir)
        text_sort = sort_key in ("map", "filename")
        if need_ps:
            matching_ids = (
                "SELECT DISTINCT d.id FROM demo_files d JOIN demo_player_stats ps ON ps.demo_id = d.id "
                + where_sql
            )
            # For text sorts, generate the locale key once per matching demo.
            # Other sorts can page the deduplicated IDs before reading summaries.
            if not text_sort:
                matching_ids += f" {order_by}{page_sql}"
                page_sql = ""
            where_sql = f"WHERE d.id IN ({matching_ids})"
        sql = (
            f"{self._COMPACT_LIST_SELECT} FROM demo_files d "
            f"LEFT JOIN demo_result_summaries rs ON rs.demo_path = d.path {where_sql} "
            f"{order_by}{page_sql}"
        )
        params_ext = [*params, max(1, int(limit)), max(0, int(offset))]
        async with aiosqlite.connect(self.db_path) as conn:
            if text_sort:
                await conn.create_function("library_text_sort_key", 1, library_text_sort_key, deterministic=True)
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(sql, params_ext)
            rows = await cur.fetchall()
            out = [dict(row) for row in rows]
            players_by_id = await self._players_by_demo_id(
                conn,
                [int(item["id"]) for item in out],
            )
            for item in out:
                item["has_result"] = bool(item["has_result"])
                item["clip_count"] = int(item["clip_count"] or 0)
                raw_targets = item.pop("analyzed_targets_json", "[]")
                try:
                    decoded_targets = json.loads(str(raw_targets))
                except (TypeError, ValueError):
                    decoded_targets = []
                item["analyzed_targets"] = (
                    [str(value) for value in decoded_targets if isinstance(value, str)]
                    if isinstance(decoded_targets, list)
                    else []
                )
                item["four_k_count"] = int(item["four_k_count"] or 0)
                item["five_k_count"] = int(item["five_k_count"] or 0)
                item["players"] = players_by_id.get(int(item["id"]), [])
            return out

    async def list_filtered_demo_ids(
        self,
        *,
        name_query: str | None = None,
        filters: DemoListFilters | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[int]:
        """Return only matching IDs, suitable for cross-page selection flows."""
        f = self._merge_demo_filters(name_query=name_query, filters=filters)
        where_sql, params, need_ps = self._build_demo_filters_sql(f)
        join_sql = ""
        if need_ps:
            join_sql = " JOIN demo_player_stats ps ON ps.demo_id = d.id "
        sql = (
            f"SELECT DISTINCT d.id FROM demo_files d {join_sql} {where_sql} "
            f"{self._LIST_ORDER_BY}"
        )
        final_params: list[Any] = list(params)
        if limit is not None:
            sql += " LIMIT ? OFFSET ?"
            final_params.extend([max(1, int(limit)), max(0, int(offset))])
        elif offset:
            # SQLite requires LIMIT when OFFSET is present; -1 means no limit.
            sql += " LIMIT -1 OFFSET ?"
            final_params.append(max(0, int(offset)))
        async with aiosqlite.connect(self.db_path) as conn:
            cur = await conn.execute(sql, final_params)
            rows = await cur.fetchall()
        return [int(row[0]) for row in rows]

    async def get_demo_list_items(
        self, demo_ids: list[int], *, summary_only: bool = False,
    ) -> list[dict[str, Any]]:
        """Batch-fetch list items while preserving first-seen ID order.

        Only detail requests need full results. Queries are chunked to stay below conservative
        SQLite bind-variable limits, and roster data is loaded in matching
        batches rather than N+1 queries.
        """
        ordered_ids = list(dict.fromkeys(int(value) for value in demo_ids))
        if not ordered_ids:
            return []

        by_id: dict[int, dict[str, Any]] = {}
        selection = (
            f"{self._COMPACT_LIST_SELECT}, rs.analysis_index_json FROM demo_files d "
            "LEFT JOIN demo_result_summaries rs ON rs.demo_path = d.path"
            if summary_only else
            f"{self._LIST_SELECT} FROM demo_files d LEFT JOIN match_results r ON r.demo_path = d.path"
        )
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            for start in range(0, len(ordered_ids), 500):
                chunk = ordered_ids[start : start + 500]
                placeholders = ",".join("?" for _ in chunk)
                cur = await conn.execute(
                    f"""
                    {selection}
                    WHERE d.id IN ({placeholders})
                    """,
                    chunk,
                )
                for row in await cur.fetchall():
                    item = dict(row)
                    try:
                        if summary_only:
                            item["analyzed_targets"] = json.loads(item.pop("analyzed_targets_json"))
                            raw_index = item.pop("analysis_index_json")
                            if item["has_result"] and raw_index is None:
                                raw_index = await self._index_legacy_result(conn, item)
                            item["analysis_index"] = json.loads(raw_index) if raw_index else None
                        else:
                            raw = item.pop("result_json", None)
                            item["result"] = await asyncio.to_thread(
                                json.loads, raw, object_hook=json_safe_item_id,
                            ) if raw else None
                        item["result_error"] = None
                    except (TypeError, ValueError) as exc:
                        item["result"] = None
                        item["result_error"] = f"损坏的解析结果：{exc}"
                    by_id[int(item["id"])] = item
            players_by_id = await self._players_by_demo_id(conn, ordered_ids)

        for demo_id, item in by_id.items():
            item["players"] = players_by_id.get(demo_id, [])
        return [by_id[demo_id] for demo_id in ordered_ids if demo_id in by_id]

    @staticmethod
    async def _index_legacy_result(conn, item: dict[str, Any]) -> str | None:
        path, created = item["path"], item["result_created_at"]
        row = await (await conn.execute(
            "SELECT result_json FROM match_results WHERE demo_path = ? AND created_at = ? ORDER BY id DESC LIMIT 1",
            (path, created),
        )).fetchone()
        if not row:
            return None

        def extract(raw):
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise ValueError("result_json is not an object")
            return _analysis_index(result)

        encoded = await asyncio.to_thread(extract, row[0])
        await conn.execute(
            "UPDATE demo_result_summaries SET analysis_index_json = ? "
            "WHERE demo_path = ? AND result_created_at = ? AND analysis_index_json IS NULL",
            (encoded, path, created),
        )
        await conn.commit()
        return encoded

    async def get_demo_list_item(self, demo_id: int) -> Optional[dict[str, Any]]:
        """与 ``list_demos`` 单条结构一致（含 ``result``），供跨页载入选中等。"""
        items = await self.get_demo_list_items([demo_id])
        return items[0] if items else None

    async def count_demos(
        self,
        *,
        name_query: str | None = None,
        filters: DemoListFilters | None = None,
    ) -> int:
        f = self._merge_demo_filters(name_query=name_query, filters=filters)
        where_sql, params, need_ps = self._build_demo_filters_sql(f)
        join_sql = ""
        if need_ps:
            join_sql = " JOIN demo_player_stats ps ON ps.demo_id = d.id "
        sql = f"SELECT COUNT(DISTINCT d.id) FROM demo_files d {join_sql} {where_sql}"
        async with aiosqlite.connect(self.db_path) as conn:
            cur = await conn.execute(sql, params)
            row = await cur.fetchone()
        if not row or row[0] is None:
            return 0
        return int(row[0])

    async def get_analysis_workspace(self, demo_path: str) -> dict[str, Any] | None:
        """Project the workspace in SQLite without materializing all players and clips in Python."""
        async with aiosqlite.connect(self.db_path) as conn:
            row = await (await conn.execute(
                "SELECT json_extract(result_json, '$.analysis_workspace') "
                "FROM match_results WHERE demo_path = ? ORDER BY id DESC LIMIT 1",
                (demo_path,),
            )).fetchone()
        if not row or not row[0]:
            return None
        return await asyncio.to_thread(json.loads, row[0], object_hook=json_safe_item_id)

    async def get_result(self, demo_path: str) -> Optional[dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as conn:
            cur = await conn.execute(
                "SELECT result_json FROM match_results WHERE demo_path = ? ORDER BY id DESC LIMIT 1",
                (demo_path,),
            )
            row = await cur.fetchone()
            if not row:
                return None
            return await asyncio.to_thread(json.loads, row[0], object_hook=json_safe_item_id)

    async def get_demo_by_id(self, demo_id: int) -> Optional[dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute("SELECT * FROM demo_files WHERE id = ?", (demo_id,))
            row = await cur.fetchone()
            if not row:
                return None
            return dict(row)

    async def get_demos_by_ids(self, demo_ids: list[int]) -> list[dict[str, Any]]:
        """Read library metadata in input order without loading analysis or roster rows."""
        ordered_ids = list(dict.fromkeys(int(value) for value in demo_ids))
        if not ordered_ids:
            return []
        by_id: dict[int, dict[str, Any]] = {}
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            for start in range(0, len(ordered_ids), 500):
                chunk = ordered_ids[start : start + 500]
                placeholders = ",".join("?" for _ in chunk)
                cur = await conn.execute(
                    f"SELECT * FROM demo_files WHERE id IN ({placeholders})",
                    chunk,
                )
                for row in await cur.fetchall():
                    by_id[int(row["id"])] = dict(row)
        return [by_id[demo_id] for demo_id in ordered_ids if demo_id in by_id]

    async def get_demo_by_path(self, demo_path: str) -> Optional[dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute("SELECT * FROM demo_files WHERE path = ?", (demo_path,))
            row = await cur.fetchone()
            if not row:
                return None
            return dict(row)

    async def get_demo_by_cached_path(self, cached_path: str) -> Optional[dict[str, Any]]:
        raw = (cached_path or "").strip()
        if not raw:
            return None
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(
                "SELECT * FROM demo_files WHERE cached_path = ? LIMIT 1",
                (raw,),
            )
            row = await cur.fetchone()
            if not row:
                return None
            return dict(row)

    async def working_copy_is_shared(self, original: str, cached: str) -> bool:
        """Legacy content-addressed copies may be writable through a second row."""
        async with aiosqlite.connect(self.db_path) as conn:
            return await (await conn.execute(
                "SELECT 1 FROM demo_files WHERE path = ? OR (cached_path = ? AND path != ?) LIMIT 1",
                (cached, cached, original),
            )).fetchone() is not None

    async def update_cached_path(
        self,
        demo_path: str,
        cached_path: str,
        *,
        content_md5: str | None = None,
        restored_original: bool = False,
    ) -> bool:
        """Persist working-copy path for a library demo (keyed by original ``path``)."""
        async with aiosqlite.connect(self.db_path) as conn:
            if restored_original:
                await self._invalidate_demo_cache(conn, demo_path)
                cur = await conn.execute(
                    "UPDATE demo_files SET cached_path = ?, content_md5 = ?, cached_source_md5 = ? WHERE path = ?",
                    (cached_path, content_md5, content_md5, demo_path),
                )
            elif content_md5:
                cur = await conn.execute(
                    """
                    UPDATE demo_files
                    SET cached_path = ?,
                        cached_source_md5 = ?,
                        content_md5 = COALESCE(NULLIF(trim(content_md5), ''), ?)
                    WHERE path = ?
                    """,
                    (cached_path, content_md5, content_md5, demo_path),
                )
            else:
                cur = await conn.execute(
                    "UPDATE demo_files SET cached_path = ? WHERE path = ?",
                    (cached_path, demo_path),
                )
            await conn.commit()
            return cur.rowcount > 0

    async def list_demo_cache_paths(self) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            rows = await (await conn.execute("""
                SELECT path, cached_path, cached_source_md5,
                       EXISTS(SELECT 1 FROM demo_custom_skin_plans p
                              WHERE p.demo_path = d.path AND p.output_sha256 IS NOT NULL) AS has_applied_plan
                FROM demo_files d
            """)).fetchall()
        return [dict(row) for row in rows]

    async def remap_cached_paths(self, old_root: str, new_root: str, *, persist_config=None, cached_paths=None) -> int:
        """Rewrite cached_path values that live under ``old_root`` to ``new_root``."""
        from .demo_cache import rewrite_path_under_root

        old = Path(old_root)
        new = Path(new_root)
        updated = 0
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(
                "SELECT id, cached_path FROM demo_files WHERE cached_path IS NOT NULL AND trim(cached_path) != ''"
            )
            rows = await cur.fetchall()
            for row in rows:
                if cached_paths is not None and Path(row["cached_path"]).resolve() not in cached_paths:
                    continue
                rewritten = rewrite_path_under_root(str(row["cached_path"]), old, new)
                if not rewritten:
                    continue
                await conn.execute(
                    "UPDATE demo_files SET cached_path = ? WHERE id = ?",
                    (rewritten, int(row["id"])),
                )
                updated += 1
            if persist_config is not None:
                persist_config()
            await conn.commit()
        return updated

    @staticmethod
    async def _invalidate_demo_cache(conn, demo_path: str) -> None:
        await conn.execute(
            "UPDATE demo_files SET cached_path = NULL, cached_source_md5 = NULL, content_md5 = NULL, status = 'loaded', "
            "error_msg = NULL, parsed_at = NULL WHERE path = ?", (demo_path,),
        )
        for table in ("match_results", "demo_result_summaries", "demo_timeline_events"):
            await conn.execute(f"DELETE FROM {table} WHERE demo_path = ?", (demo_path,))
        await conn.execute("UPDATE demo_custom_skin_plans SET output_sha256 = NULL WHERE demo_path = ?", (demo_path,))

    async def invalidate_all_demo_caches(self, demo_paths: list[str] | None = None) -> int:
        """Clear cached_path and force analyzed demos back to ``loaded`` for re-parse."""
        async with aiosqlite.connect(self.db_path) as conn:
            if demo_paths is None:
                rows = await (await conn.execute("SELECT path FROM demo_files")).fetchall()
                demo_paths = [row[0] for row in rows]
            for demo_path in demo_paths:
                await self._invalidate_demo_cache(conn, demo_path)
            await conn.commit()
        return len(demo_paths)

    async def upsert_custom_skin_plan(
        self,
        demo_path: str,
        steamid: str,
        plan_json: dict[str, Any] | str,
        *,
        output_sha256: str | None = None,
    ) -> None:
        """Persist a cosmetics rewrite plan keyed by ``(demo_path, steamid)``."""
        if isinstance(plan_json, str):
            payload = plan_json
        else:
            payload = json.dumps(plan_json, ensure_ascii=False)
        now = utc_now_iso()
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute(
                """
                INSERT INTO demo_custom_skin_plans(
                    demo_path, steamid, plan_json, output_sha256, updated_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(demo_path, steamid) DO UPDATE SET
                    plan_json = excluded.plan_json,
                    output_sha256 = excluded.output_sha256,
                    updated_at = excluded.updated_at
                """,
                (str(demo_path), str(steamid), payload, output_sha256, now),
            )
            await conn.commit()

    async def get_custom_skin_plan(
        self,
        demo_path: str,
        steamid: str,
    ) -> Optional[dict[str, Any]]:
        """Return one plan row with ``plan_json`` decoded, or ``None``."""
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(
                """
                SELECT demo_path, steamid, plan_json, output_sha256, updated_at
                FROM demo_custom_skin_plans
                WHERE demo_path = ? AND steamid = ?
                """,
                (str(demo_path), str(steamid)),
            )
            row = await cur.fetchone()
        if not row:
            return None
        item = dict(row)
        item["plan_json"] = json.loads(str(item["plan_json"]), object_hook=json_safe_item_id)
        return item

    async def list_custom_skin_plans_for_demo(
        self,
        demo_path: str,
    ) -> list[dict[str, Any]]:
        """Return all custom plans for ``demo_path`` (``plan_json`` decoded).

        Ordered by ``steamid`` for stable multi-player rewrite chains.
        """
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(
                """
                SELECT demo_path, steamid, plan_json, output_sha256, updated_at
                FROM demo_custom_skin_plans
                WHERE demo_path = ?
                ORDER BY steamid ASC
                """,
                (str(demo_path),),
            )
            rows = await cur.fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["plan_json"] = json.loads(str(item["plan_json"]), object_hook=json_safe_item_id)
            out.append(item)
        return out

    async def delete_custom_skin_plans_for_demo(self, demo_path: str) -> int:
        """Delete all custom skin plans for ``demo_path``. Returns rows removed."""
        async with aiosqlite.connect(self.db_path) as conn:
            cur = await conn.execute(
                "DELETE FROM demo_custom_skin_plans WHERE demo_path = ?",
                (str(demo_path),),
            )
            await conn.commit()
            return int(cur.rowcount or 0)

    @staticmethod
    def _independent_cache_path(raw: str | None) -> Path | None:
        from .demo_cache import is_under_directory, resolve_demo_cache_root

        if not raw:
            return None
        cached = Path(raw)
        if not cached.is_file() or cached.is_symlink() or not is_under_directory(cached, resolve_demo_cache_root()):
            return None
        return cached.resolve() if cached.stat().st_nlink == 1 else None

    @staticmethod
    async def _cache_referenced(conn, cached: Path, excluding_id: int) -> bool:
        await conn.create_function("points_to_cache", 1, lambda value: Path(value).resolve() == cached)
        query = """SELECT 1 FROM demo_files
                   WHERE points_to_cache(path)
                      OR (id != ? AND cached_path IS NOT NULL AND points_to_cache(cached_path))
                   LIMIT 1"""
        return await (await conn.execute(query, (excluding_id,))).fetchone() is not None

    async def exclusive_demo_cache(self, demo: dict[str, Any]) -> Path | None:
        """Only an independent working copy inside the cache belongs to this row."""
        cached = self._independent_cache_path(demo.get("cached_path"))
        if cached:
            async with aiosqlite.connect(self.db_path) as conn:
                if not await self._cache_referenced(conn, cached, demo["id"]):
                    return cached
        return None

    async def delete_demo(self, demo_id: int) -> bool:
        """删除库内记录。磁盘文件保留时，下次扫描可重新进入待入库。"""
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cursor = await conn.execute("SELECT path, cached_path FROM demo_files WHERE id = ?", (demo_id,))
            demo = await cursor.fetchone()
            if not demo:
                return False
            disk_path, raw_cache = demo
            original = Path(disk_path).resolve()
            cached_path = self._independent_cache_path(raw_cache)
            if not original.is_file():
                # Removing the library entry must not delete the last playable copy.
                cached_path = None
            if cached_path and await self._cache_referenced(conn, cached_path, demo_id):
                cached_path = None
            # Historical rows may spell the same original through a directory alias.
            await conn.create_function("points_to_original", 1, lambda value: Path(value).resolve() == original)
            await conn.execute(
                "UPDATE demo_files SET cached_path = NULL WHERE cached_path IS NOT NULL AND points_to_original(cached_path)"
            )
            await conn.execute("DELETE FROM match_results WHERE demo_path = ?", (disk_path,))
            await conn.execute("DELETE FROM demo_result_summaries WHERE demo_path = ?", (disk_path,))
            await conn.execute("DELETE FROM demo_timeline_events WHERE demo_path = ?", (disk_path,))
            await conn.execute("DELETE FROM demo_roster_cache WHERE demo_id = ?", (demo_id,))
            await conn.execute("DELETE FROM demo_player_stats WHERE demo_id = ?", (demo_id,))
            await conn.execute("DELETE FROM demo_custom_skin_plans WHERE demo_path = ?", (disk_path,))
            await conn.execute("DELETE FROM demo_files WHERE id = ?", (demo_id,))
            await conn.commit()
            if cached_path:
                # The row deletion is durable. Protect newly registered files while reclaiming its working copy.
                await conn.execute("BEGIN IMMEDIATE")
                try:
                    from .demo_cache import _unlink_managed_demo

                    if self._independent_cache_path(raw_cache) == cached_path:
                        if not await self._cache_referenced(conn, cached_path, demo_id):
                            _unlink_managed_demo(cached_path)
                except OSError:
                    logger.warning("Failed to delete cached demo file: %s", cached_path)
        return True


    async def update_display_name(self, demo_id: int, display_name: str | None) -> bool:
        """仅更新库中展示名；``None`` 或空串会清空 ``display_name``（列表仍用磁盘 ``filename``）。"""
        normalized = (display_name or "").strip() or None
        async with aiosqlite.connect(self.db_path) as conn:
            cur = await conn.execute(
                "UPDATE demo_files SET display_name = ? WHERE id = ?",
                (normalized, demo_id),
            )
            await conn.commit()
            return cur.rowcount > 0

    async def update_remark(self, demo_id: int, remark: str | None) -> bool:
        async with aiosqlite.connect(self.db_path) as conn:
            cur = await conn.execute(
                "UPDATE demo_files SET remark = ? WHERE id = ?",
                (remark, demo_id),
            )
            await conn.commit()
            return cur.rowcount > 0

    @staticmethod
    def _discovered_not_already_in_library_sql(alias: str = "d") -> str:
        """待入库列表去重：排除主库已有 demo，以及与其它 pending 重复的条目（保留 id 最小的一条）。"""
        a = alias
        preferred_row = f"""(
            ing.status != 'pending'
            OR ing.id < {a}.id
        )"""
        # Keep the three duplicate keys in separate anti-joins.  A single
        # correlated subquery joined by OR makes SQLite scan demo_files once
        # per pending row; the split form is equivalent by De Morgan's law and
        # lets every branch use its dedicated index.
        return f"""
        AND NOT EXISTS (
            SELECT 1 FROM demo_files ing
            WHERE ing.id != {a}.id
            AND ing.path COLLATE NOCASE = {a}.path
            AND {preferred_row}
        )
        AND NOT EXISTS (
            SELECT 1 FROM demo_files ing
            WHERE ing.id != {a}.id
            AND ing.filename COLLATE NOCASE = {a}.filename
            AND {preferred_row}
        )
        AND NOT EXISTS (
            SELECT 1 FROM demo_files ing
            WHERE ing.id != {a}.id
            AND {a}.content_md5 IS NOT NULL
            AND trim({a}.content_md5) != ''
            AND ing.content_md5 = {a}.content_md5
            AND {preferred_row}
        )
        """

    async def list_discovered_page(
        self,
        limit: int = 200,
        offset: int = 0,
        name_query: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """Return one pending-ingest page and its total from one DB snapshot."""
        where_sql = (
            " FROM demo_files d WHERE d.status = 'pending'"
            + self._discovered_not_already_in_library_sql("d")
        )
        params: list[Any] = []
        if name_query:
            where_sql += " AND d.filename LIKE ?"
            params.append(f"%{name_query}%")

        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute("BEGIN")
            count_cur = await conn.execute("SELECT COUNT(*)" + where_sql, params)
            count_row = await count_cur.fetchone()
            total = int(count_row[0]) if count_row else 0
            list_sql = (
                "SELECT d.id, d.path, d.filename, d.file_size, d.source, d.added_at"
                + where_sql
                + " ORDER BY d.added_at DESC, d.id DESC LIMIT ? OFFSET ?"
            )
            list_cur = await conn.execute(list_sql, [*params, limit, offset])
            rows = [dict(row) for row in await list_cur.fetchall()]
        return rows, total

    async def list_discovered_demos(
        self,
        limit: int = 200,
        offset: int = 0,
        name_query: str | None = None,
    ) -> list[dict[str, Any]]:
        """列出已发现但尚未入库（status='pending'）的 demo。"""
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            sql = (
                "SELECT d.id, d.path, d.filename, d.file_size, d.source, d.added_at "
                "FROM demo_files d WHERE d.status = 'pending'"
                + self._discovered_not_already_in_library_sql("d")
            )
            params: list[Any] = []
            if name_query:
                sql += " AND d.filename LIKE ?"
                params.append(f"%{name_query}%")
            sql += " ORDER BY d.added_at DESC, d.id DESC LIMIT ? OFFSET ?"
            params.extend([limit, offset])
            cur = await conn.execute(sql, params)
            return [dict(r) for r in await cur.fetchall()]

    async def count_discovered_demos(self, name_query: str | None = None) -> int:
        async with aiosqlite.connect(self.db_path) as conn:
            sql = (
                "SELECT COUNT(*) FROM demo_files d WHERE d.status = 'pending'"
                + self._discovered_not_already_in_library_sql("d")
            )
            params: list[Any] = []
            if name_query:
                sql += " AND d.filename LIKE ?"
                params.append(f"%{name_query}%")
            cur = await conn.execute(sql, params)
            row = await cur.fetchone()
            return int(row[0]) if row else 0

    async def purge_deleted_demo_files(self, watch_root: str, existing_paths: set[str]) -> int:
        """Delete missing rows owned by one successfully scanned watch root.

        用临时表收集现有路径集合，然后单条 ``DELETE ... WHERE path NOT IN (SELECT ...)`` 级联清理，
        避免全表预读和 ``NOT IN`` 参数数量限制。
        """
        batch_size = 500
        all_paths = list(existing_paths)
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute("CREATE TEMP TABLE IF NOT EXISTS _tmp_existing_paths (path TEXT PRIMARY KEY)")
            await conn.execute("DELETE FROM _tmp_existing_paths")
            for i in range(0, len(all_paths), batch_size):
                chunk = all_paths[i:i + batch_size]
                await conn.executemany("INSERT INTO _tmp_existing_paths(path) VALUES (?)", [(p,) for p in chunk])
            await conn.execute(
                "CREATE TEMP TABLE IF NOT EXISTS _tmp_missing_demo_ids (id INTEGER PRIMARY KEY, path TEXT NOT NULL)"
            )
            await conn.execute("DELETE FROM _tmp_missing_demo_ids")
            await conn.execute(
                """
                INSERT INTO _tmp_missing_demo_ids(id, path)
                SELECT id, path FROM demo_files d
                WHERE watch_root = ? AND path NOT IN (SELECT path FROM _tmp_existing_paths)
                  AND NOT EXISTS(SELECT 1 FROM demo_custom_skin_plans p WHERE p.demo_path = d.path)
                """,
                (watch_root,),
            )
            # Absence from a depth-limited scan is not evidence of deletion.
            candidates = await (await conn.execute("""
                SELECT id, path, cached_path FROM demo_files
                WHERE id IN (SELECT id FROM _tmp_missing_demo_ids)
            """)).fetchall()
            def retained_ids():
                retained = []
                for demo_id, path, cached in candidates:
                    try:
                        Path(path).stat()
                    except FileNotFoundError:
                        if not cached or not Path(cached).is_file():
                            continue
                    retained.append((demo_id,))
                return retained
            await conn.executemany(
                "DELETE FROM _tmp_missing_demo_ids WHERE id = ?",
                await asyncio.to_thread(retained_ids),
            )
            await conn.execute("DELETE FROM match_results WHERE demo_path IN (SELECT path FROM _tmp_missing_demo_ids)")
            await conn.execute("DELETE FROM demo_result_summaries WHERE demo_path IN (SELECT path FROM _tmp_missing_demo_ids)")
            await conn.execute("DELETE FROM demo_timeline_events WHERE demo_path IN (SELECT path FROM _tmp_missing_demo_ids)")
            await conn.execute("DELETE FROM demo_roster_cache WHERE demo_id IN (SELECT id FROM _tmp_missing_demo_ids)")
            await conn.execute("DELETE FROM demo_player_stats WHERE demo_id IN (SELECT id FROM _tmp_missing_demo_ids)")
            await conn.execute(
                "DELETE FROM demo_custom_skin_plans WHERE demo_path IN (SELECT path FROM _tmp_missing_demo_ids)"
            )
            cur = await conn.execute("DELETE FROM demo_files WHERE id IN (SELECT id FROM _tmp_missing_demo_ids)")
            await conn.commit()
            total = cur.rowcount
            if total:
                logger.info("purge_deleted_demo_files: root=%s removed=%d", watch_root, total)
            return total

    @staticmethod
    def _path_under_watch_roots(path: str, active_watch_roots: Iterable[str]) -> bool:
        try:
            resolved = Path(path).expanduser().resolve()
        except OSError:
            return False
        for root in active_watch_roots:
            try:
                resolved.relative_to(Path(root).expanduser().resolve())
            except (OSError, ValueError):
                continue
            return True
        return False

    async def purge_stale_pending_demos(self, active_watch_roots: Iterable[str]) -> int:
        """Delete pending-ingest rows whose file is missing or outside current watch roots.

        Only ``status='pending'`` rows are removed; ingested library demos are untouched.
        """
        roots = [str(Path(root).expanduser().resolve()) for root in active_watch_roots if str(root or "").strip()]
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(
                """SELECT id, path FROM demo_files d WHERE status = 'pending'
                     AND cached_path IS NULL
                     AND NOT EXISTS(SELECT 1 FROM demo_custom_skin_plans p WHERE p.demo_path = d.path)"""
            )
            rows = await cur.fetchall()

        stale_ids: list[int] = []
        stale_paths: list[str] = []
        for row in rows:
            path = str(row["path"] or "")
            if not path:
                stale_ids.append(int(row["id"]))
                continue
            try:
                exists = Path(path).is_file()
            except OSError:
                exists = False
            if not exists or not self._path_under_watch_roots(path, roots):
                stale_ids.append(int(row["id"]))
                stale_paths.append(path)

        if not stale_ids:
            return 0

        async with aiosqlite.connect(self.db_path) as conn:
            placeholders = ",".join("?" * len(stale_ids))
            path_placeholders = ",".join("?" * len(stale_paths)) if stale_paths else ""
            if stale_paths:
                await conn.execute(
                    f"DELETE FROM match_results WHERE demo_path IN ({path_placeholders})",
                    tuple(stale_paths),
                )
                await conn.execute(
                    f"DELETE FROM demo_result_summaries WHERE demo_path IN ({path_placeholders})",
                    tuple(stale_paths),
                )
                await conn.execute(
                    f"DELETE FROM demo_timeline_events WHERE demo_path IN ({path_placeholders})",
                    tuple(stale_paths),
                )
            await conn.execute(
                f"DELETE FROM demo_roster_cache WHERE demo_id IN ({placeholders})",
                tuple(stale_ids),
            )
            await conn.execute(
                f"DELETE FROM demo_player_stats WHERE demo_id IN ({placeholders})",
                tuple(stale_ids),
            )
            cur = await conn.execute(
                f"DELETE FROM demo_files WHERE id IN ({placeholders})",
                tuple(stale_ids),
            )
            await conn.commit()
            total = cur.rowcount
            if total:
                logger.info(
                    "purge_stale_pending_demos: removed=%d active_roots=%d",
                    total,
                    len(roots),
                )
            return total

    async def all_content_md5_hexes(self) -> set[str]:
        """已入库 demo 的内容 MD5 集合，供 zip 解压前去重。"""
        if not self.ingest_md5_supported:
            return set()
        async with aiosqlite.connect(self.db_path) as conn:
            cur = await conn.execute(
                "SELECT content_md5 FROM demo_files WHERE content_md5 IS NOT NULL AND length(trim(content_md5)) > 0",
            )
            rows = await cur.fetchall()
        return {str(r[0]) for r in rows if r and r[0]}

    async def get_zip_extract_state(self, zip_path: str) -> Optional[dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(
                "SELECT zip_path, mtime_ns, size_bytes, zip_md5, updated_at FROM zip_extract_state WHERE zip_path = ?",
                (zip_path,),
            )
            row = await cur.fetchone()
        return dict(row) if row else None

    async def zip_unchanged_since_extract(self, zip_path: str, mtime_ns: int, size_bytes: int) -> bool:
        """若库中已记录同一 zip 且 mtime+大小未变，则不应再次解压（避免每次扫描生成 _fromzip_*_N.dem）。"""
        async with aiosqlite.connect(self.db_path) as conn:
            cur = await conn.execute(
                "SELECT mtime_ns, size_bytes FROM zip_extract_state WHERE zip_path = ?",
                (zip_path,),
            )
            row = await cur.fetchone()
        if not row:
            return False
        return int(row[0]) == int(mtime_ns) and int(row[1]) == int(size_bytes)

    async def record_zip_extracted(
        self,
        zip_path: str,
        mtime_ns: int,
        size_bytes: int,
        *,
        zip_md5: str | None = None,
    ) -> None:
        now = utc_now_iso()
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute(
                """
                INSERT INTO zip_extract_state(zip_path, mtime_ns, size_bytes, updated_at, zip_md5)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(zip_path) DO UPDATE SET
                    mtime_ns = excluded.mtime_ns,
                    size_bytes = excluded.size_bytes,
                    updated_at = excluded.updated_at,
                    zip_md5 = COALESCE(excluded.zip_md5, zip_extract_state.zip_md5)
                """,
                (zip_path, int(mtime_ns), int(size_bytes), now, zip_md5),
            )
            await conn.commit()
