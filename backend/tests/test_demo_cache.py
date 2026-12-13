"""Tests for Demo working-copy cache."""

from __future__ import annotations

import asyncio
import stat
from pathlib import Path

import pytest

from app.demo_cache import (
    copy_demo_into_cache,
    copy_original_to_temp_input,
    default_demo_cache_root,
    ensure_row_cached,
    migrate_cache_files,
    rewrite_path_under_root,
)
from app.demo_db import DemoDB
from app.env_utils import AppConfig, save_config


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("CS2_INSIGHT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CS2_INSIGHT_CONFIG", str(tmp_path / "config.json"))


@pytest.fixture()
def demo_file(tmp_path: Path) -> Path:
    source = tmp_path / "originals" / "match.dem"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"demo-bytes-1234567890")
    return source


def test_copy_demo_into_cache_is_idempotent(tmp_path: Path, demo_file: Path, monkeypatch):
    cache_root = tmp_path / "cache"
    monkeypatch.setattr("app.demo_cache.get_data_dir", lambda: tmp_path)
    first = copy_demo_into_cache(demo_file, content_md5="aabbccddeeff0011", cache_root=cache_root)
    second = copy_demo_into_cache(demo_file, content_md5="aabbccddeeff0011", cache_root=cache_root)
    assert first.cached_path == second.cached_path
    assert first.cached_path.is_file()
    assert first.cached_path.read_bytes() == demo_file.read_bytes()
    assert first.created is True
    assert second.reused_existing is True


@pytest.mark.parametrize("legacy", ["new", "readonly", "original", "hardlink", "other_original"])
def test_readonly_demo_gets_independent_writable_cache(tmp_path, monkeypatch, legacy):
    from app import demo_cache

    root = tmp_path / "cache"
    root.mkdir()
    original = root / "abcdef123456.dem"
    original.write_bytes(b"original bytes")
    original.chmod(stat.S_IREAD)
    monkeypatch.setattr(demo_cache, "resolve_demo_cache_root", lambda: root)
    db = DemoDB(tmp_path / "library.sqlite")

    async def run():
        await db.init_db()
        await db.add_demo(str(original), content_md5=original.stem)
        old = root / "old.dem"
        expected = original.read_bytes()
        if legacy in ("readonly", "other_original"):
            expected = b"already customized"
            old.write_bytes(expected)
            old.chmod(stat.S_IREAD)
        if legacy == "other_original":
            await db.add_demo(str(old))
        if legacy == "hardlink":
            old.hardlink_to(original)
        if legacy != "new":
            await db.update_cached_path(str(original), str(original if legacy == "original" else old))
        working = await ensure_row_cached(db, await db.get_demo_by_path(str(original)))
        assert not working.samefile(original)
        assert working.read_bytes() == expected
        assert working.stat().st_mode & stat.S_IWUSR
        working.write_bytes(b"edited copy")
        row = await db.get_demo_by_path(str(original))
        assert await ensure_row_cached(db, row) == working
        assert working.read_bytes() == b"edited copy"
        assert original.read_bytes() == b"original bytes"
        assert not original.stat().st_mode & stat.S_IWUSR
        if legacy == "other_original":
            assert not working.samefile(old)
            assert old.read_bytes() == expected
            assert not old.stat().st_mode & stat.S_IWUSR

    try:
        asyncio.run(run())
    finally:
        original.chmod(stat.S_IREAD | stat.S_IWRITE)


def test_rewrite_and_migrate_cache_files(tmp_path: Path, demo_file: Path):
    old_root = tmp_path / "old-cache"
    new_root = tmp_path / "new-cache"
    materialize = copy_demo_into_cache(demo_file, content_md5="1122334455667788", cache_root=old_root)
    stats = migrate_cache_files(old_root, new_root)
    assert stats["moved"] == 1
    assert stats["failed"] == 0
    rewritten = rewrite_path_under_root(str(materialize.cached_path), old_root, new_root)
    assert rewritten is not None
    assert Path(rewritten).is_file()


def test_copy_original_to_temp_input_is_independent_of_cache(tmp_path: Path, demo_file: Path):
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    cached = cache_dir / "working.dem"
    cached.write_bytes(b"POLLUTED-CACHE")

    temp_in = copy_original_to_temp_input(demo_file, cache_dir)
    try:
        assert temp_in.is_file()
        assert temp_in.resolve() != cached.resolve()
        assert temp_in.parent == cache_dir.resolve()
        assert temp_in.read_bytes() == demo_file.read_bytes()
        assert cached.read_bytes() == b"POLLUTED-CACHE"
    finally:
        temp_in.unlink(missing_ok=True)


def test_ensure_row_cached_persists_path(tmp_path: Path, demo_file: Path, monkeypatch):
    monkeypatch.setattr("app.demo_cache.get_data_dir", lambda: tmp_path)
    monkeypatch.setattr("app.demo_cache.resolve_demo_cache_root", lambda cfg=None: tmp_path / "demo-cache")
    db_path = tmp_path / "test.db"
    db = DemoDB(db_path)

    async def _run():
        await db.init_db()
        demo_id, inserted = await db.add_demo(str(demo_file), file_size=demo_file.stat().st_size, status="loaded")
        assert inserted
        row = await db.get_demo_by_id(demo_id)
        assert row is not None
        assert not row.get("cached_path")
        cached = await ensure_row_cached(db, row)
        assert cached.is_file()
        refreshed = await db.get_demo_by_id(demo_id)
        assert refreshed is not None
        assert Path(refreshed["cached_path"]).resolve() == cached.resolve()
        # Historical path (original) stays as join key
        assert Path(refreshed["path"]).resolve() == demo_file.resolve()

    asyncio.run(_run())


def test_default_cache_root_under_data_dir(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("app.demo_cache.get_data_dir", lambda: tmp_path)
    assert default_demo_cache_root() == (tmp_path / "demo-cache").resolve()


def test_clear_cache_preserves_originals_and_unmanaged_files(tmp_path, monkeypatch):
    from app.demo_cache import clear_demo_cache, cache_status_payload, file_md5
    root = tmp_path / "mixed"
    root.mkdir()
    original, cached, note = [root / name for name in ("source.dem", "working.dem", "notes.txt")]
    original.write_bytes(b"original")
    cached.write_bytes(b"rewritten")
    note.write_text("keep me")
    monkeypatch.setattr("app.demo_cache.resolve_demo_cache_root", lambda cfg=None: root)
    db = DemoDB(tmp_path / "db.sqlite")
    async def run():
        await db.init_db()
        await db.add_demo(str(original), status="done")
        await db.update_cached_path(str(original), str(cached), content_md5=file_md5(original))
        stats = cache_status_payload(cache_rows=await db.list_demo_cache_paths())
        assert stats["file_count"] == 1
        assert stats["total_bytes"] == len(b"rewritten")
        await clear_demo_cache(db)
        assert (await db.get_demo_by_path(str(original)))["cached_path"] is None
        assert original.read_bytes() == b"original"
        assert note.read_text() == "keep me"
        assert not cached.exists()
        # A legacy row can point cached_path at its original. Never delete it.
        await db.update_cached_path(str(original), str(original))
        stats = cache_status_payload(cache_rows=await db.list_demo_cache_paths())
        assert stats["file_count"] == stats["demo_cached"] == 0
        assert stats["demo_total"] == stats["demo_uncached"] == 1
        await clear_demo_cache(db)
        assert original.read_bytes() == b"original"
    asyncio.run(run())


@pytest.mark.parametrize("cache_kind", ["self", "other_original", "other_original_alias", "concurrent_alias", "shared", "outside", "owned"])
def test_remove_library_row_only_unlinks_its_exclusive_working_copy(tmp_path, monkeypatch, cache_kind):
    root = tmp_path / "cache"
    root.mkdir()
    monkeypatch.setattr("app.demo_cache.resolve_demo_cache_root", lambda: root)
    original = root / "original.dem"
    other = root / "other.dem"
    candidate = {"self": original, "other_original": other, "outside": tmp_path / "outside.dem"}.get(cache_kind, root / "working.dem")
    if cache_kind in {"other_original_alias", "concurrent_alias"}:
        (root / "subdir").mkdir()
        candidate = root / "subdir" / ".." / other.name
    for path in {original, other, candidate}:
        path.write_bytes(b"preserve")
    db = DemoDB(tmp_path / "db.sqlite")

    async def run():
        await db.init_db()
        row_id, _ = await db.add_demo(str(original))
        other_id, _ = await db.add_demo(str(other))
        await db.update_cached_path(str(original), str(candidate))
        if cache_kind == "shared":
            await db.update_cached_path(str(other), str(candidate))
        if cache_kind in {"other_original", "other_original_alias"}:
            await db.delete_demo(other_id)
        if cache_kind == "concurrent_alias":
            assert all(await asyncio.gather(db.delete_demo(other_id), db.delete_demo(row_id)))
        else:
            assert await db.delete_demo(row_id)
        assert await DemoDB(db.db_path).get_demo_by_id(row_id) is None

    asyncio.run(run())
    assert original.read_bytes() == other.read_bytes() == b"preserve"
    assert candidate.exists() == (cache_kind != "owned")


def test_missing_rewritten_cache_retains_plan_but_clears_applied_and_parse_state(tmp_path, demo_file, monkeypatch):
    from app.demo_cache import file_md5
    monkeypatch.setattr("app.demo_cache.resolve_demo_cache_root", lambda cfg=None: tmp_path / "cache")
    db = DemoDB(tmp_path / "db.sqlite")
    async def run():
        await db.init_db()
        await db.add_demo(str(demo_file), status="done", content_md5="old-rewritten-hash")
        await db.update_cached_path(str(demo_file), str(tmp_path / "lost.dem"))
        await db.save_result(str(demo_file), {"players": {"old": {}}})
        plan = {"replacements": {"10": {"paint_index": 340}}}
        await db.upsert_custom_skin_plan(str(demo_file), "1", plan, output_sha256="old-output")
        row = await db.get_demo_by_path(str(demo_file))
        row.update(analysis_index={"old": {}}, result={"players": {"old": {}}})
        cached = await ensure_row_cached(db, row)
        assert "analysis_index" not in row and "result" not in row
        reopened = DemoDB(db.db_path)
        row = await reopened.get_demo_by_path(str(demo_file))
        stored = await reopened.get_custom_skin_plan(str(demo_file), "1")
        assert cached.read_bytes() == demo_file.read_bytes()
        assert row["status"] == "loaded"
        assert row["content_md5"] == file_md5(demo_file)
        assert await reopened.get_result(str(demo_file)) is None
        assert stored["plan_json"] == plan
        assert stored["output_sha256"] is None
    asyncio.run(run())


@pytest.mark.parametrize("same_content", [False, True])
def test_migration_rejects_existing_destination_before_copying(tmp_path, same_content):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir(); new.mkdir()
    (old / "a.dem").write_bytes(b"first")
    (old / "b.dem").write_bytes(b"second")
    (new / "b.dem").write_bytes(b"second" if same_content else b"other")
    with pytest.raises(FileExistsError):
        migrate_cache_files(old, new)
    assert (old / "a.dem").is_file() and (old / "b.dem").is_file()
    assert not (new / "a.dem").exists()
    assert (new / "b.dem").read_bytes() == (b"second" if same_content else b"other")


def test_migration_copy_failure_leaves_all_sources_and_can_retry(tmp_path, monkeypatch):
    import shutil
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    for name in ("a.dem", "b.dem"):
        (old / name).write_bytes(name.encode())
    real_copy = shutil.copyfileobj
    calls = 0
    def fail_second(source, output):
        nonlocal calls
        calls += 1
        if calls == 2:
            output.write(b"partial")
            raise OSError("disk full")
        return real_copy(source, output)
    with monkeypatch.context() as patch:
        patch.setattr(shutil, "copyfileobj", fail_second)
        with pytest.raises(OSError, match="disk full"):
            migrate_cache_files(old, new)
    assert list(new.glob("*.dem")) == []
    assert len(list(old.glob("*.dem"))) == 2
    assert migrate_cache_files(old, new)["moved"] == 2
    assert (new / "b.dem").read_bytes() == b"b.dem"


def test_migration_config_failure_rolls_back_database_and_keeps_sources(tmp_path, monkeypatch):
    from app import demo_cache
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    source = tmp_path / "source.dem"
    source.write_bytes(b"original")
    cached = old / "cache.dem"
    cached.write_bytes(b"modified")
    config = AppConfig(demo_cache_directory=str(old))
    monkeypatch.setattr(demo_cache, "load_config", lambda: config)
    def save(cfg):
        if cfg.demo_cache_directory == str(new):
            raise OSError("config locked")
    monkeypatch.setattr(demo_cache, "save_config", save)
    db = DemoDB(tmp_path / "db.sqlite")
    async def run():
        await db.init_db()
        await db.add_demo(str(source), status="done")
        await db.update_cached_path(str(source), str(cached))
        with pytest.raises(OSError, match="config locked"):
            await demo_cache.migrate_demo_cache_root(db, str(new))
        assert (await db.get_demo_by_path(str(source)))["cached_path"] == str(cached)
        assert cached.read_bytes() == b"modified"
        assert config.demo_cache_directory == str(old)
        monkeypatch.setattr(demo_cache, "save_config", lambda cfg: None)
        await demo_cache.migrate_demo_cache_root(db, str(new))
        assert (await db.get_demo_by_path(str(source)))["cached_path"] == str(new / cached.name)
        assert (new / cached.name).read_bytes() == b"modified"
        assert not cached.exists()
    asyncio.run(run())


def test_cleanup_keeps_only_copy_changed_original_and_applied_skin(tmp_path, monkeypatch):
    from app import demo_cache

    root = tmp_path / "cache"
    monkeypatch.setattr(demo_cache, "load_config", lambda: AppConfig(demo_cache_directory=str(root)))
    db = DemoDB(tmp_path / "db.sqlite")

    async def scenario():
        await db.init_db()
        copies = {}
        watch_root = str(tmp_path)
        for name in ("missing", "changed", "custom", "clean"):
            original = tmp_path / f"{name}.dem"
            original.write_bytes(b"same bytes")
            await db.add_demo(str(original), status="done", watch_root=watch_root)
            working = await ensure_row_cached(db, await db.get_demo_by_path(str(original)))
            copies[name] = working
            await db.save_result(str(original), {"players": {"a": {}}})
            await db.upsert_custom_skin_plan(str(original), "1", {"slot": name},
                                             output_sha256="custom" if name == "custom" else None)
        assert len(set(copies.values())) == 4
        copies["custom"].write_bytes(b"customized")
        (tmp_path / "missing.dem").unlink()
        (tmp_path / "changed.dem").write_bytes(b"other data")
        result = await demo_cache.clear_demo_cache(db)
        assert (result["protected_demos"], result["removed_files"], result["demos_invalidated"]) == (3, 1, 1)
        reopened = DemoDB(db.db_path)
        assert await reopened.purge_deleted_demo_files(watch_root, set()) == 0
        for name, working in copies.items():
            original = str(tmp_path / f"{name}.dem")
            row = await reopened.get_demo_by_path(original)
            assert (await reopened.get_custom_skin_plan(original, "1"))["plan_json"] == {"slot": name}
            if name == "clean":
                assert not working.exists() and row["cached_path"] is None
                assert await reopened.get_result(original) is None
            else:
                assert working.is_file() and row["cached_path"] == str(working)
                assert row["status"] == "done"
                assert await reopened.get_result(original)
        assert copies["custom"].read_bytes() == b"customized"

    asyncio.run(scenario())


def test_migration_and_clear_retire_replay_files_for_working_paths_only(tmp_path, monkeypatch):
    from app import demo_cache
    from app.features.demo_analysis import replay_cache_owners, replay_cache_storage

    old, new = tmp_path / "old", tmp_path / "new"
    cfg = AppConfig(demo_cache_directory=str(old))
    monkeypatch.setattr(demo_cache, "load_config", lambda: cfg)
    monkeypatch.setattr(demo_cache, "save_config", lambda cfg: None)
    replay_root = replay_cache_storage.replay_cache_namespace_root("frames")
    assert replay_root.is_relative_to(tmp_path)
    replay_cache_owners.mark_owner_index_ready()

    def register(path, name):
        asset = replay_root / name
        asset.write_bytes(b"frames")
        replay_cache_owners.register_replay_cache_entry("frames", str(path), name, [asset])
        return asset

    async def run():
        db = DemoDB(tmp_path / "db.sqlite")
        await db.init_db()
        source = tmp_path / "original.dem"
        source.write_bytes(b"original")
        await db.add_demo(str(source))
        working = await ensure_row_cached(db, await db.get_demo_by_path(str(source)))
        original_replay = register(source, "original")
        old_replay = register(working, "old")
        moved = await demo_cache.migrate_demo_cache_root(db, str(new))
        assert moved["replay"]["removed_files"] == 1
        assert original_replay.exists() and not old_replay.exists()
        new_replay = register(new / working.name, "new")
        cleared = await demo_cache.clear_demo_cache(db)
        assert cleared["replay"]["removed_files"] == 1
        assert original_replay.exists() and not new_replay.exists()

    asyncio.run(run())


def test_unmarked_legacy_copies_must_match_the_original_byte_for_byte(tmp_path):
    from app.demo_cache import _can_restore_working

    source, working = tmp_path / "original.dem", tmp_path / "legacy.dem"
    source.write_bytes(b"original")
    owner = {"path": str(source)}
    for payload in (b"modified", b"short"):
        working.write_bytes(payload)
        assert not _can_restore_working(working, owner)
    working.write_bytes(source.read_bytes())
    assert _can_restore_working(working, owner)


def test_cleanup_preserves_shared_last_copy_and_scan_keeps_its_owner(tmp_path, monkeypatch):
    from app import demo_cache

    root = tmp_path / "cache"
    root.mkdir()
    monkeypatch.setattr(demo_cache, "load_config", lambda: AppConfig(demo_cache_directory=str(root)))
    db = DemoDB(tmp_path / "db.sqlite")

    async def scenario():
        await db.init_db()
        missing = str(tmp_path / "missing.dem")
        existing = tmp_path / "other.dem"
        existing.write_bytes(b"other")
        shared = root / "shared.dem"
        shared.write_bytes(b"last copy")
        for path in (str(existing), missing):
            await db.add_demo(path, watch_root=str(tmp_path))
            await db.update_cached_path(path, str(shared))
        assert (await demo_cache.clear_demo_cache(db))["removed_files"] == 0
        assert await db.purge_deleted_demo_files(str(tmp_path), set()) == 0
        assert await db.purge_stale_pending_demos([]) == 0
        assert (await DemoDB(db.db_path).get_demo_by_path(missing))["cached_path"] == str(shared)
        assert shared.read_bytes() == b"last copy"

    asyncio.run(scenario())
