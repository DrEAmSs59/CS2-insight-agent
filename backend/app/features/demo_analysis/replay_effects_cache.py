"""Shared compressed effect tracks. Only inflate tracks overlapping a replay window."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import uuid
import zipfile
import zlib
from pathlib import Path
from typing import Any

from ...demoparser_runtime import REQUIRED_DEMOPARSER_VERSION
from .replay_cache_storage import (
    replay_cache_namespace_root,
    replay_cache_namespace_roots,
)
from .replay_cache_owners import invalidate_owner_index, register_replay_cache_entry

logger = logging.getLogger(__name__)

# Bump when smoke/inferno track geometry decoding changes (axes, packing, etc.).
CACHE_VERSION = 9


def _cache_root() -> Path:
    return replay_cache_namespace_root("effects")


def _cache_roots() -> tuple[Path, ...]:
    primary = _cache_root()
    roots = [primary]
    for candidate in replay_cache_namespace_roots("effects", create_primary=False):
        if candidate not in roots:
            roots.append(candidate)
    return tuple(roots)


def demo_cache_key(demo_path: str, tick_rate: float = 64.0) -> str | None:
    try:
        path = Path(demo_path).resolve()
        stat = path.stat()
    except OSError:
        return None
    raw = f"{CACHE_VERSION}|{REQUIRED_DEMOPARSER_VERSION}|{path}|{stat.st_mtime_ns}|{stat.st_size}|{tick_rate:.6f}"
    return hashlib.sha256(raw.encode("utf-8", errors="replace")).hexdigest()[:40]


def track_archive(key: str) -> Path | None:
    if not isinstance(key, str) or len(key) != 40 or any(char not in "0123456789abcdef" for char in key):
        return None
    return next((p for root in _cache_roots() if (p := root / f"{key}.zip").is_file()), None)


def load_tracks(
    demo_path: str, *, tick_rate: float = 64.0, start_tick: int | None = None, end_tick: int | None = None,
) -> dict[str, Any] | None:
    key = demo_cache_key(demo_path, tick_rate)
    path = track_archive(key) if key else None
    if path is None:
        return None
    try:
        stat = path.stat()
        with zipfile.ZipFile(path) as archive:
            payload = json.loads(archive.read("index.json"))
            if payload["version"] != CACHE_VERSION or payload["cache_key"] != key:
                raise ValueError("mismatched replay effects index")
            tracks = []
            for i, (start, end) in enumerate(payload.pop("bounds")):
                if (start_tick is not None and end < start_tick) or (end_tick is not None and start > end_tick):
                    continue
                tracks.append(json.loads(archive.read(str(i))))
            return {**payload, "tracks": tracks}
    except OSError as exc:
        logger.warning("Unable to open replay effect archive %s: %s", path, exc)
        return None
    except (KeyError, TypeError, ValueError, zipfile.BadZipFile, zlib.error) as exc:
        logger.warning("Invalid replay effect archive %s: %s", path, exc)
        # Reject its Parquet index until rebuilt. Avoid unlinking a concurrent replacement.
        try:
            current = path.stat()
            if (current.st_ino, current.st_mtime_ns, current.st_size) == (stat.st_ino, stat.st_mtime_ns, stat.st_size):
                path.unlink(missing_ok=True)
        except OSError as error:
            logger.warning("Unable to remove invalid replay archive %s: %s", path, error)
        return None


def remove_tracks_for_demos(
    demo_paths: list[str],
    *,
    register_survivors: bool = False,
    stale_only: bool = False,
) -> dict[str, int]:
    """Remove sparse-effects entries for several Demo paths in one traversal."""
    normalized_to_key = {
        os.path.normcase(os.path.abspath(os.path.expanduser(str(path)))): demo_cache_key(path)
        for path in demo_paths
    }
    wanted = set(normalized_to_key)
    removed_files = 0
    removed_bytes = 0
    seen: set[str] = set()
    for root in _cache_roots():
        if not root.is_dir():
            continue
        matched_keys = set() if stale_only else {key for key in normalized_to_key.values() if key}
        for meta_path in root.glob("*.meta.json"):
            try:
                payload = json.loads(meta_path.read_text(encoding="utf-8"))
                cached_path = payload.get("demo_path") if isinstance(payload, dict) else None
                if not cached_path:
                    continue
                normalized_cached_path = os.path.normcase(
                    os.path.abspath(os.path.expanduser(str(cached_path)))
                )
                cache_key = meta_path.name.removesuffix(".meta.json")
                if normalized_cached_path in wanted:
                    if stale_only and payload.get("version") == CACHE_VERSION:
                        # Preserve valid alternate tick rates for the current Demo and parser.
                        if cache_key == demo_cache_key(cached_path, float(payload["tick_rate"])):
                            continue
                    matched_keys.add(cache_key)
                elif register_survivors:
                    register_replay_cache_entry(
                        "effects",
                        str(cached_path),
                        cache_key,
                        (p for p in (root / f"{cache_key}.zip", root / f"{cache_key}.json", root / f"{cache_key}.pkl", meta_path) if p.is_file()),
                    )
            except Exception as exc:  # noqa: BLE001 - cleanup skips unknown files
                logger.warning("replay effects cache metadata read failed for %s: %s", meta_path, exc)
        for matched_key in matched_keys:
            for path in (root / f"{matched_key}.zip", root / f"{matched_key}.json", root / f"{matched_key}.pkl", root / f"{matched_key}.meta.json"):
                path_key = str(path.absolute()).casefold()
                if path_key in seen or not path.is_file():
                    continue
                seen.add(path_key)
                try:
                    size = int(path.stat().st_size)
                    path.unlink(missing_ok=True)
                    removed_files += 1
                    removed_bytes += size
                except OSError as exc:
                    logger.warning("replay effects cache cleanup failed for %s: %s", path, exc)
    return {"removed_files": removed_files, "removed_bytes": removed_bytes}


def remove_tracks_for_demo(demo_path: str) -> dict[str, int]:
    """Remove sparse-effects entries attributed to one Demo path."""
    return remove_tracks_for_demos([demo_path])


def save_tracks(
    demo_path: str,
    *,
    tick_rate: float = 64.0,
    tracks: list[dict[str, Any]],
    capabilities: dict[str, Any],
    warnings: list[str] | None = None,
) -> str:
    key = demo_cache_key(demo_path, tick_rate)
    if not key:
        raise FileNotFoundError(demo_path)
    root = _cache_root()
    path = root / f"{key}.zip"
    nonce = uuid.uuid4().hex
    tmp = root / f"{key}.{nonce}.partial"
    meta_path = root / f"{key}.meta.json"
    meta_tmp = root / f"{key}.{nonce}.meta.partial"
    resolved_demo_path = str(Path(demo_path).resolve())
    payload = {
        "version": CACHE_VERSION,
        "cache_key": key,
        "demo_path": resolved_demo_path,
        "bounds": [(int(t.get("start_tick", 0)), int(t.get("end_tick", 0))) for t in tracks],
        "capabilities": capabilities or {},
        "warnings": list(warnings or []),
    }
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            archive.writestr("index.json", json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
            for i, track in enumerate(tracks):
                archive.writestr(str(i), json.dumps(track, ensure_ascii=False, separators=(",", ":")))
        meta_tmp.write_text(
            json.dumps(
                {
                    "version": CACHE_VERSION,
                    "demo_path": resolved_demo_path,
                    "cache_key": key,
                    "tick_rate": tick_rate,
                },
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            encoding="utf-8",
        )
        if demo_cache_key(demo_path, tick_rate) != key:
            raise ValueError("Demo changed while saving replay effects")
        tmp.replace(path)
        meta_tmp.replace(meta_path)
        remove_tracks_for_demos([resolved_demo_path], stale_only=True)
        try:
            register_replay_cache_entry(
                "effects",
                resolved_demo_path,
                key,
                (path, meta_path),
            )
        except OSError as exc:
            invalidate_owner_index()
            logger.warning("replay effects owner index update failed: %s", exc)
        logger.info(
            "replay effects track cache saved key=%s tracks=%s bytes=%s",
            key,
            len(tracks),
            path.stat().st_size,
        )
        return key
    finally:
        tmp.unlink(missing_ok=True)
        meta_tmp.unlink(missing_ok=True)


def filter_tracks_for_window(
    tracks: list[dict[str, Any]],
    *,
    start_tick: int,
    end_tick: int,
) -> list[dict[str, Any]]:
    """Keep tracks overlapping the replay window; preserve pre-window sample state."""
    out: list[dict[str, Any]] = []
    for track in tracks:
        try:
            track_start = int(track.get("start_tick"))
            track_end = int(track.get("end_tick"))
        except (TypeError, ValueError):
            continue
        if track_end < start_tick or track_start > end_tick:
            continue
        samples = list(track.get("samples") or [])
        useful: list[dict[str, Any]] = []
        pre: dict[str, Any] | None = None
        for sample in samples:
            try:
                sample_tick = int(sample.get("tick"))
            except (TypeError, ValueError):
                continue
            if sample_tick < start_tick:
                pre = sample
                continue
            if sample_tick > end_tick:
                break
            useful.append(sample)
        if pre is not None and (not useful or int(useful[0]["tick"]) > start_tick):
            useful = [{**pre, "tick": start_tick}, *useful]
        if not useful and pre is None:
            continue
        clipped = dict(track)
        clipped["start_tick"] = max(track_start, start_tick)
        clipped["end_tick"] = min(track_end, end_tick)
        clipped["samples"] = useful or ([pre] if pre is not None else [])
        out.append(clipped)
    return out
