"""Demo working-copy cache: copy originals into a configurable cache root.

Historical rows keep ``demo_files.path`` as the original absolute path (join key).
Working I/O uses ``cached_path`` once materialized.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import shutil
import stat
import tempfile
import uuid
import weakref
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .env_utils import get_data_dir, load_config, save_config
from .replay_storage_guard import replay_access

logger = logging.getLogger(__name__)

_DEFAULT_CACHE_DIRNAME = "demo-cache"
_copy_locks = weakref.WeakValueDictionary()


def library_copy_lock(path: Path) -> asyncio.Lock:
    return _copy_locks.setdefault(_norm(path), asyncio.Lock())


@dataclass(frozen=True)
class MaterializeResult:
    cached_path: Path
    created: bool
    reused_existing: bool


def default_demo_cache_root() -> Path:
    return (get_data_dir() / _DEFAULT_CACHE_DIRNAME).resolve()


def resolve_demo_cache_root(cfg: Any | None = None) -> Path:
    """Return the configured cache root (create if missing). Empty config → data/demo-cache."""
    config = cfg if cfg is not None else load_config()
    raw = str(getattr(config, "demo_cache_directory", "") or "").strip()
    root = Path(raw).expanduser() if raw else default_demo_cache_root()
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def _norm(path: Path | str) -> str:
    return os.path.normcase(str(Path(path).resolve()))


def is_under_directory(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def cache_entry_name(*, content_md5: str | None, source: Path, demo_id: int | None = None) -> str:
    digest = str(content_md5 or "").strip().lower()
    if len(digest) >= 8 and all(ch in "0123456789abcdef" for ch in digest):
        return f"{digest}.dem"
    seed = f"{demo_id or 0}|{_norm(source)}|{source.name}".encode("utf-8", errors="ignore")
    return f"demo_{hashlib.sha1(seed).hexdigest()[:20]}.dem"


def file_md5(path: Path, *, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.md5()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def ensure_writable_demo_copy(path: Path) -> None:
    """Only call on an application-owned copy, never on the library original."""
    mode = path.stat().st_mode
    if not mode & stat.S_IWUSR:
        path.chmod(mode | stat.S_IWUSR)


def copy_writable_demo(source: Path, destination: Path) -> None:
    shutil.copy2(source, destination)
    ensure_writable_demo_copy(destination)


def copy_demo_into_cache(
    source: Path,
    *,
    content_md5: str | None = None,
    demo_id: int | None = None,
    cache_root: Path | None = None,
    fresh: bool = False,
) -> MaterializeResult:
    """Copy ``source`` into the cache root. Idempotent when size matches an existing entry."""
    src = source.resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Demo source missing: {src}")
    root = (cache_root or resolve_demo_cache_root()).resolve()
    root.mkdir(parents=True, exist_ok=True)
    dest = root / cache_entry_name(content_md5=content_md5, source=src, demo_id=demo_id)
    # Different library rows may have identical source bytes but independent skin plans.
    if fresh:
        dest = root / f"demo_{uuid.uuid4().hex}.dem"
    while dest.is_symlink() or (dest.is_file() and (dest.samefile(src) or dest.stat().st_nlink > 1)):
        dest = dest.with_stem(dest.stem + ".working")
    if dest.is_file():
        ensure_writable_demo_copy(dest)
        if dest.stat().st_size == src.stat().st_size:
            return MaterializeResult(cached_path=dest, created=False, reused_existing=True)

    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".demo_cache_", suffix=".dem", dir=str(root))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        copy_writable_demo(src, tmp_path)
        os.replace(tmp_path, dest)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    logger.info("Demo cache materialized: %s -> %s", src, dest)
    return MaterializeResult(cached_path=dest, created=True, reused_existing=False)


def new_library_copy(source: Path) -> tuple[Path, str]:
    result = copy_demo_into_cache(source, fresh=True)
    try:
        # Snapshot the original digest before compatibility or cosmetic rewrites.
        return result.cached_path, file_md5(result.cached_path)
    except BaseException:
        result.cached_path.unlink(missing_ok=True)
        raise


async def ensure_row_cached(demo_db: Any, row: dict[str, Any]) -> Path:
    with replay_access():
        async with library_copy_lock(Path(row["path"])):
            if not row.get("cached_path") or not Path(row["cached_path"]).is_file():
                latest = await demo_db.get_demo_by_path(row["path"])
                if not latest:
                    raise FileNotFoundError(f"Demo library row removed: {row['path']}")
                row.update(latest)
            return await materialize_locked_row(demo_db, row)


async def materialize_locked_row(demo_db: Any, row: dict[str, Any]) -> Path:
    """Ensure a library row has a usable cached copy; return its path.

    Historical rows: ``path`` is the original file. Missing/invalid ``cached_path``
    triggers a copy from ``path`` into the cache root and persists ``cached_path``.
    """
    original = Path(str(row.get("path") or ""))
    cached_raw = str(row.get("cached_path") or "").strip()
    cached_is_original = False
    if cached_raw:
        cached = Path(cached_raw)
        cached_is_original = original.is_file() and cached.is_file() and cached.samefile(original)
        if cached.is_file() and not cached_is_original:
            if (cached.is_symlink() or cached.stat().st_nlink > 1
                    or await demo_db.working_copy_is_shared(str(original), str(cached.resolve()))):
                # Preserve customized bytes while detaching from other names for the file.
                result = await asyncio.to_thread(copy_demo_into_cache, cached, fresh=True)
                try:
                    if not await demo_db.update_cached_path(str(original), str(result.cached_path)):
                        raise FileNotFoundError(f"Demo library row removed: {original}")
                except Exception:
                    result.cached_path.unlink(missing_ok=True)
                    raise
                row["cached_path"] = str(result.cached_path)
                return result.cached_path
            ensure_writable_demo_copy(cached)
            return cached.resolve()

    if not original.is_file():
        raise FileNotFoundError(f"Demo original missing: {original}")

    restored_original = not cached_is_original and (
        bool(cached_raw) or bool(await demo_db.list_custom_skin_plans_for_demo(str(original)))
    )
    working, md5 = await asyncio.to_thread(new_library_copy, original)
    try:
        if not await demo_db.update_cached_path(
            str(original), str(working), content_md5=md5, restored_original=restored_original,
        ):
            raise FileNotFoundError(f"Demo library row removed: {original}")
    except Exception:
        working.unlink(missing_ok=True)
        raise
    row["cached_path"] = str(working)
    if restored_original:
        row.update(status="loaded", error_msg=None, parsed_at=None, content_md5=md5)
        row.pop("analysis_index", None)
        row.pop("result", None)
    if md5 and not str(row.get("content_md5") or "").strip():
        row["content_md5"] = md5
    return working


def copy_original_to_temp_input(original: Path, cache_dir: Path) -> Path:
    """Copy an immutable source baseline into a unique temp dem under ``cache_dir``.

    The normal caller passes the persistent compatible baseline derived from
    the library original. The legacy fallback may still pass the original
    directly. Either way a prior rewritten ``cached_path`` is never overwritten
    until rewrite succeeds.
    """
    src = Path(original)
    if not src.is_file():
        raise FileNotFoundError(f"Demo original missing: {src}")
    dest_dir = Path(cache_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f".{src.stem}.skin-input-{uuid.uuid4().hex}.dem"
    try:
        copy_writable_demo(src, dest)
    except Exception:
        try:
            dest.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return dest.resolve()


def _unlink_managed_demo(path: Path) -> None:
    if not path.is_symlink() and path.stat().st_nlink == 1:
        ensure_writable_demo_copy(path)
    path.unlink()


@dataclass
class _CacheInventory:
    working: dict[Path, list[dict[str, Any]]]
    baselines: dict[Path, dict[str, Any]]

    @property
    def files(self) -> list[Path]:
        return [*self.working, *self.baselines, *(p.with_suffix(".json") for p in self.baselines)]


def _inventory(root: Path, rows: list[dict[str, Any]]) -> _CacheInventory:
    from .demo_compat_service import owned_baselines

    originals = {Path(row["path"]).resolve() for row in rows}
    working: dict[Path, list[dict[str, Any]]] = {}
    for row in rows:
        raw = row.get("cached_path")
        if not raw:
            continue
        path = Path(raw)
        if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1:
            continue
        path = path.resolve()
        if path not in originals and path.is_relative_to(root):
            working.setdefault(path, []).append(row)
    return _CacheInventory(working, owned_baselines(root, originals | set(working)))


def _can_restore_working(path: Path, row: dict[str, Any]) -> bool:
    if row.get("has_applied_plan"):
        return False
    source = Path(row["path"])
    try:
        if not source.is_file() or source.samefile(path):
            return False
        digest = row.get("cached_source_md5")
        if not digest and len(path.stem) == 32 and all(ch in "0123456789abcdef" for ch in path.stem):
            digest = path.stem  # Legacy working copies used the original MD5 as the name.
        if digest:
            return file_md5(source) == digest
        # Unmarked legacy copies may be the only surviving version after a replacement.
        if path.stat().st_size != source.stat().st_size:
            return False
        with source.open("rb") as original, path.open("rb") as working:
            while True:
                chunk = original.read(1024 * 1024)
                if chunk != working.read(1024 * 1024):
                    return False
                if not chunk:
                    return True
    except OSError:
        return False


def migrate_cache_files(old_root: Path, new_root: Path, *, paths=None) -> dict[str, int]:
    """Copy managed files first; the caller removes sources after publishing paths."""
    old, new = old_root.resolve(), new_root.resolve()
    if _norm(old) == _norm(new):
        return {"moved": 0, "skipped": 0, "failed": 0}
    if is_under_directory(new, old) or is_under_directory(old, new):
        raise ValueError("新旧 Demo 缓存目录不能相互包含")
    sources = list(paths) if paths is not None else [p for p in old.rglob("*") if p.is_file()]
    pairs = [(src, new / src.relative_to(old)) for src in sources]
    for _, dest in pairs:
        if dest.is_symlink() or not is_under_directory(dest, new) or dest.exists():
            raise FileExistsError(f"缓存目标已存在，请选择空目录或先移走冲突文件：{dest}")
    copied = []
    try:
        for src, dest in pairs:
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as output:
                copied.append(dest)
                with src.open("rb") as source:
                    shutil.copyfileobj(source, output)
            shutil.copystat(src, dest)
            ensure_writable_demo_copy(dest)
    except Exception:
        for dest in copied:
            dest.unlink(missing_ok=True)
        raise
    return {"moved": len(copied), "skipped": 0, "failed": 0}


def rewrite_path_under_root(path: str, old_root: Path, new_root: Path) -> str | None:
    """If path is under old_root, return the equivalent path under new_root."""
    raw = (path or "").strip()
    if not raw:
        return None
    try:
        current = Path(raw).resolve()
        rel = current.relative_to(old_root.resolve())
    except (OSError, ValueError):
        return None
    return str((new_root.resolve() / rel).resolve())


def _migration_plan(root: Path, rows: list[dict[str, Any]]) -> tuple[_CacheInventory, list[Path]]:
    from .demo_compat_service import can_rebuild_baseline

    inventory = _inventory(root, rows)
    old_files = inventory.files
    # A baseline derived from another migrated file would point to a stale source
    # and file ID. Rebuild it on demand only when that source is still verified.
    for path, manifest in list(inventory.baselines.items()):
        if Path(manifest["identity"]["source"]) in inventory.working and can_rebuild_baseline(manifest):
            del inventory.baselines[path]
    return inventory, old_files


async def _retire_working_replays(paths: list[Path]) -> dict[str, Any]:
    from .features.demo_analysis.replay_cache_storage import remove_demo_replay_caches

    try:
        result = await asyncio.to_thread(remove_demo_replay_caches, [str(path) for path in paths])
    except OSError as exc:
        # A locked replay index must not report an already committed migration as failed.
        result = {"removed_files": 0, "removed_bytes": 0, "errors": [str(exc)]}
    if result["errors"]:
        logger.warning("部分工作副本的回放缓存清理失败：%s", result["errors"])
    return result


async def migrate_demo_cache_root(demo_db: Any, destination: str) -> dict[str, Any]:
    """Move cache files, update DB cached_path rows, then persist config."""
    dest_raw = (destination or "").strip()
    if not dest_raw:
        raise ValueError("Demo 缓存路径不能为空")
    new_root = Path(dest_raw).expanduser().resolve()
    new_root.mkdir(parents=True, exist_ok=True)

    cfg = load_config()
    old_root = resolve_demo_cache_root(cfg)
    if _norm(old_root) == _norm(new_root):
        cfg.demo_cache_directory = str(new_root)
        save_config(cfg)
        return {
            "path": str(new_root),
            "moved": 0,
            "skipped": 0,
            "failed": 0,
            "db_updated": 0,
            "unchanged": True,
        }

    rows = await demo_db.list_demo_cache_paths()
    inventory, old_files = await asyncio.to_thread(_migration_plan, old_root, rows)
    paths = inventory.files
    stats = await asyncio.to_thread(migrate_cache_files, old_root, new_root, paths=paths)
    previous_config_path = cfg.demo_cache_directory
    cfg.demo_cache_directory = str(new_root)
    try:
        from .demo_compat_service import bind_migrated_baseline
        for path, manifest in inventory.baselines.items():
            await asyncio.to_thread(bind_migrated_baseline, new_root / path.name, manifest)
        db_updated = await demo_db.remap_cached_paths(
            str(old_root), str(new_root), persist_config=lambda: save_config(cfg), cached_paths=set(inventory.working),
        )
    except Exception:
        cfg.demo_cache_directory = previous_config_path
        save_config(cfg)
        for src in paths:
            (new_root / src.relative_to(old_root)).unlink(missing_ok=True)
        raise
    for src in old_files:
        try:
            _unlink_managed_demo(src)
        except OSError:
            logger.exception("迁移成功，但未能清理旧缓存副本：%s", src)
    return {
        "path": str(new_root),
        "previous_path": str(old_root),
        "moved": stats["moved"],
        "skipped": stats["skipped"] + len(old_files) - len(paths),
        "failed": stats["failed"],
        "db_updated": db_updated,
        "replay": await _retire_working_replays(list(inventory.working)),
        "unchanged": False,
    }


async def clear_demo_cache(demo_db: Any) -> dict[str, Any]:
    """Remove regenerable Demo files only. A shared path must be safe for every owner."""
    root = resolve_demo_cache_root(load_config())
    rows = await demo_db.list_demo_cache_paths()
    result, invalidated_paths, removed_working, failures = await asyncio.to_thread(_clear_files, root, rows)
    result["demos_invalidated"] = await demo_db.invalidate_all_demo_caches(invalidated_paths)
    result["replay"] = await _retire_working_replays(removed_working)
    if failures:
        raise OSError(f"部分缓存文件无法删除，已保留对应记录：{'；'.join(failures)}")
    return result


def _clear_files(root: Path, rows: list[dict[str, Any]]):
    from .demo_compat_service import can_rebuild_baseline

    inventory = _inventory(root, rows)
    removed_files = 0
    removed_bytes = 0
    protected = 0
    invalidated_paths = []
    removed_working = []
    failures = []

    def remove(path: Path) -> bool:
        nonlocal removed_bytes, removed_files
        try:
            size = path.stat().st_size
            _unlink_managed_demo(path)
            removed_files += 1
            removed_bytes += size
            return True
        except OSError:
            failures.append(str(path))
            logger.exception("Failed to delete cache file %s", path)
            return False

    for path, manifest in inventory.baselines.items():
        if not can_rebuild_baseline(manifest):
            protected += 1
        elif remove(path):
            remove(path.with_suffix(".json"))
    for path, owners in inventory.working.items():
        if not all(_can_restore_working(path, row) for row in owners):
            protected += 1
        elif remove(path):
            invalidated_paths.extend(row["path"] for row in owners)
            removed_working.append(path)
    return {
        "path": str(root),
        "removed_files": removed_files,
        "removed_bytes": removed_bytes,
        "protected_demos": protected,
    }, invalidated_paths, removed_working, failures


def cache_status_payload(*, cache_rows: list[dict[str, Any]]) -> dict[str, Any]:
    cfg = load_config()
    root = resolve_demo_cache_root(cfg)
    inventory = _inventory(root, cache_rows)
    paths = inventory.files
    cached = sum(len(owners) for owners in inventory.working.values())
    return {
        "path": str(root),
        "default_path": str(default_demo_cache_root()),
        "custom": bool(str(getattr(cfg, "demo_cache_directory", "") or "").strip()),
        "file_count": len(paths),
        "total_bytes": sum(p.stat().st_size for p in paths),
        "baseline_count": len(inventory.baselines),
        "demo_total": len(cache_rows),
        "demo_cached": cached,
        "demo_uncached": len(cache_rows) - cached,
    }
