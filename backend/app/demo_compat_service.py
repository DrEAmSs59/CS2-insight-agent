"""One-time, persistent compatibility preflight for local CS2 demos."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import threading
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from .demo_cache import copy_writable_demo, ensure_writable_demo_copy, resolve_demo_cache_root
from .demo_playback_compat import (
    PATCH_REVISION,
    PlaybackDemoReport,
    repair_demo_in_place,
)
from .env_utils import get_data_dir
from .demo_terminal_phase import demo_sha256, repair_terminal_phase_in_place

logger = logging.getLogger(__name__)

_CACHE_SCHEMA = 1
_CACHE_NAME = "demo-playback-compat-cache.json"
_EDGE_BYTES = 64 * 1024
_MAX_RECORDS = 2048
_BASELINE_SCHEMA = 1
_cache_lock = threading.RLock()
_path_locks: dict[str, threading.Lock] = {}
_baseline_locks: dict[str, threading.Lock] = {}


@dataclass(frozen=True)
class _RecordingRepair:
    source_sha256: str
    report: PlaybackDemoReport
    header: bytes
    offset: int
    tail: bytes


# Final-round repairs usually change just the PBDEMS2 offsets and a few
# terminal frames. Keep one bounded delta, never a second full match on disk.
_MAX_REPAIR_TAIL = 1024 * 1024
_recent_repair: _RecordingRepair | None = None


@dataclass(frozen=True)
class DemoCompatibilityEnsureResult:
    report: PlaybackDemoReport
    cached: bool


def _cache_path() -> Path:
    return get_data_dir() / _CACHE_NAME


def _path_key(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))


def _fingerprint(path: Path) -> dict[str, Any]:
    stat = path.stat()
    digest = hashlib.sha256()
    with path.open("rb") as reader:
        digest.update(reader.read(_EDGE_BYTES))
        if stat.st_size > _EDGE_BYTES:
            reader.seek(max(0, stat.st_size - _EDGE_BYTES))
            digest.update(reader.read(_EDGE_BYTES))
    return {
        "size": int(stat.st_size),
        "mtime_ns": int(stat.st_mtime_ns),
        "device": int(stat.st_dev),
        "inode": int(stat.st_ino),
        "edge_sha256": digest.hexdigest(),
    }


def _load_cache(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return {"schema": _CACHE_SCHEMA, "records": {}}
    if not isinstance(raw, dict) or raw.get("schema") != _CACHE_SCHEMA:
        return {"schema": _CACHE_SCHEMA, "records": {}}
    if not isinstance(raw.get("records"), dict):
        raw["records"] = {}
    return raw


def _save_cache(path: Path, cache: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_file = tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
        delete=False,
    )
    temp_path = Path(temp_file.name)
    try:
        with temp_file as writer:
            json.dump(cache, writer, ensure_ascii=False, separators=(",", ":"))
            writer.flush()
            os.fsync(writer.fileno())
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


def _record_result(source: Path, report: PlaybackDemoReport, *, fingerprint: dict[str, Any] | None = None) -> None:
    """Persist a verified compatibility result for the file at its current path."""

    if fingerprint is None:
        fingerprint = _fingerprint(source)
    with _cache_lock:
        cache_path = _cache_path()
        cache = _load_cache(cache_path)
        records = cache.setdefault("records", {})
        records[_path_key(source)] = {
            "patch_revision": PATCH_REVISION,
            "fingerprint": fingerprint,
            "report": asdict(report),
        }
        while len(records) > _MAX_RECORDS:
            records.pop(next(iter(records)))
        try:
            _save_cache(cache_path, cache)
        except OSError:
            logger.exception("Could not persist demo compatibility cache: %s", cache_path)


def _baseline_identity(
    source: Path,
    fingerprint: dict[str, Any],
    *,
    allow_truncated_packet_tail: bool,
) -> dict[str, Any]:
    return {
        "schema": _BASELINE_SCHEMA,
        "patch_revision": PATCH_REVISION,
        "allow_truncated_packet_tail": allow_truncated_packet_tail,
        "source": _path_key(source),
        "source_fingerprint": fingerprint,
    }


def _baseline_paths(
    source: Path,
    cache_dir: Path,
    fingerprint: dict[str, Any],
    *,
    allow_truncated_packet_tail: bool,
) -> tuple[Path, Path, dict[str, Any]]:
    identity = _baseline_identity(
        source,
        fingerprint,
        allow_truncated_packet_tail=allow_truncated_packet_tail,
    )
    baseline = cache_dir / _baseline_name(identity)
    return baseline, baseline.with_suffix(".json"), identity


def _baseline_name(identity: dict[str, Any]) -> str:
    encoded = json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f".skin-compat-v{identity['patch_revision']}-{hashlib.sha256(encoded).hexdigest()}.dem"


def owned_baselines(root: Path, reserved: set[Path]) -> dict[Path, dict[str, Any]]:
    """Identify complete baseline pairs, including older patch revisions, in a mixed directory."""
    entries = {}
    for meta in root.glob(".skin-compat-v*.json"):
        demo = meta.with_suffix(".dem")
        if demo in reserved or meta in reserved or meta.is_symlink() or demo.is_symlink():
            continue
        manifest = _load_baseline_manifest(meta)
        if not manifest or manifest.get("schema") != _BASELINE_SCHEMA:
            continue
        identity = manifest.get("identity")
        if not isinstance(identity, dict) or identity.get("schema") != _BASELINE_SCHEMA:
            continue
        source = identity.get("source")
        if not isinstance(source, str) or not Path(source).is_absolute() or not isinstance(identity.get("patch_revision"), int):
            continue
        if demo.name != _baseline_name(identity) or not isinstance(identity.get("source_fingerprint"), dict):
            continue
        try:
            if (demo.stat().st_nlink == meta.stat().st_nlink == 1
                    and manifest.get("baseline_fingerprint") == _fingerprint(demo)):
                entries[demo] = manifest
        except OSError:
            continue
    return entries


def can_rebuild_baseline(manifest: dict[str, Any]) -> bool:
    identity = manifest["identity"]
    try:
        return _fingerprint(Path(identity["source"])) == identity["source_fingerprint"]
    except OSError:
        return False


def bind_migrated_baseline(destination: Path, manifest: dict[str, Any]) -> None:
    """A copy has a different file ID, so the source manifest cannot be used verbatim."""
    fingerprint = _fingerprint(destination)
    expected = manifest["baseline_fingerprint"]
    if any(fingerprint[key] != expected[key] for key in ("size", "edge_sha256")):
        raise OSError(f"迁移后的 Demo 兼容副本校验失败：{destination}")
    _save_cache(destination.with_suffix(".json"), {**manifest, "baseline_fingerprint": fingerprint})


def _load_baseline_manifest(path: Path) -> dict[str, Any] | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return raw if isinstance(raw, dict) else None


def _baseline_is_bound_to_source(
    baseline: Path,
    manifest_path: Path,
    identity: dict[str, Any],
) -> bool:
    if not baseline.is_file():
        return False
    manifest = _load_baseline_manifest(manifest_path)
    if manifest is None or manifest.get("identity") != identity:
        return False
    expected = manifest.get("baseline_fingerprint")
    if not isinstance(expected, dict):
        return False
    try:
        return _fingerprint(baseline) == expected
    except OSError:
        return False


def ensure_compatible_baseline(
    source_path: os.PathLike[str] | str,
    cache_dir: os.PathLike[str] | str,
    *,
    allow_truncated_packet_tail: bool = True,
) -> Path:
    """Return an immutable, source-bound compatibility baseline in ``cache_dir``.

    The library original is never modified. A baseline is rebuilt whenever the
    source fingerprint or compatibility patch revision changes. Publication is
    atomic, and a manifest binds the cached bytes back to the exact source
    fingerprint so an unrelated working-cache file can never be reused.
    """

    baseline, _ = _verified_baseline(source_path, cache_dir, allow_truncated_packet_tail=allow_truncated_packet_tail)
    return baseline


def _verified_baseline(
    source_path: os.PathLike[str] | str,
    cache_dir: os.PathLike[str] | str,
    *,
    allow_truncated_packet_tail: bool,
) -> tuple[Path, DemoCompatibilityEnsureResult]:
    source = Path(source_path).resolve(strict=True)
    if not source.is_file() or source.suffix.lower() != ".dem":
        raise FileNotFoundError(f"Demo file not found: {source}")
    root = Path(cache_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    source_fingerprint = _fingerprint(source)
    baseline, manifest_path, identity = _baseline_paths(
        source,
        root,
        source_fingerprint,
        allow_truncated_packet_tail=allow_truncated_packet_tail,
    )
    lock_key = _path_key(baseline)
    with _cache_lock:
        baseline_lock = _baseline_locks.setdefault(lock_key, threading.Lock())

    with baseline_lock:
        if baseline.is_file():
            if baseline.is_symlink() or baseline.stat().st_nlink > 1:
                raise OSError(f"兼容缓存指向共享文件，无法独立修补：{baseline}")
            ensure_writable_demo_copy(baseline)
        if _baseline_is_bound_to_source(baseline, manifest_path, identity):
            try:
                checked = ensure_demo_compatible(
                    baseline,
                    allow_truncated_packet_tail=allow_truncated_packet_tail,
                )
                if _fingerprint(source) != source_fingerprint:
                    raise RuntimeError("demo source changed while compatibility baseline was checked")
                return baseline.resolve(), checked
            except Exception:  # noqa: BLE001 - corrupt cache is rebuilt from the original
                logger.warning(
                    "Discarding invalid demo compatibility baseline: %s",
                    baseline,
                    exc_info=True,
                )

        baseline.unlink(missing_ok=True)
        manifest_path.unlink(missing_ok=True)
        fd, temp_name = tempfile.mkstemp(
            prefix=".skin-compat-build-",
            suffix=".dem",
            dir=str(root),
        )
        os.close(fd)
        temp_path = Path(temp_name)
        published = False
        try:
            copy_writable_demo(source, temp_path)
            if allow_truncated_packet_tail:
                # A rebuilt baseline is an independent copy too. Reuse only
                # byte-identical, verified repairs, never for strict reads.
                report = ensure_recording_copy_compatible(
                    source, temp_path, demo_sha256(source),
                ).report
            else:
                report = _repair_compatibility_in_place(temp_path, allow_truncated_packet_tail=False)
            if _fingerprint(source) != source_fingerprint:
                raise RuntimeError("demo source changed while compatibility baseline was built")
            os.replace(temp_path, baseline)
            published = True
            manifest = {
                "schema": _BASELINE_SCHEMA,
                "identity": identity,
                "baseline_fingerprint": _fingerprint(baseline),
                "report": asdict(report),
            }
            _save_cache(manifest_path, manifest)
            _record_result(baseline, report)
            logger.info("Demo compatibility baseline materialized: %s -> %s", source, baseline)
            return baseline.resolve(), DemoCompatibilityEnsureResult(report, cached=False)
        except Exception:
            if published:
                baseline.unlink(missing_ok=True)
                manifest_path.unlink(missing_ok=True)
            raise
        finally:
            temp_path.unlink(missing_ok=True)


def _cached_result(
    cache: dict[str, Any],
    key: str,
    fingerprint: dict[str, Any],
) -> DemoCompatibilityEnsureResult | None:
    record = cache.get("records", {}).get(key)
    if not isinstance(record, dict):
        return None
    if record.get("patch_revision") != PATCH_REVISION:
        return None
    if record.get("fingerprint") != fingerprint:
        return None
    try:
        report = PlaybackDemoReport(**record["report"])
        if report.terminal_phase_checked is not True or report.remaining_terminal_phase_fields != 0:
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return DemoCompatibilityEnsureResult(report=report, cached=True)


def _lookup(source: Path, fingerprint: dict[str, Any]) -> DemoCompatibilityEnsureResult | None:
    with _cache_lock:
        return _cached_result(_load_cache(_cache_path()), _path_key(source), fingerprint)


def compatible_demo_for_read(source: Path) -> tuple[Path, DemoCompatibilityEnsureResult]:
    """Reuse a verified input for playback; repair unknown inputs on a private baseline."""
    hit = _lookup(source, _fingerprint(source))
    if hit is not None:
        return source, hit
    return _verified_baseline(source, resolve_demo_cache_root(), allow_truncated_packet_tail=True)


def _recording_repair(source: Path, repaired: Path, digest: str, report: PlaybackDemoReport) -> _RecordingRepair | None:
    # Prove the entire middle is unchanged. Earlier edits (e.g. legacy messages)
    # outside the budget use the ordinary full audit again.
    output_size = repaired.stat().st_size
    limit = min(source.stat().st_size, output_size)
    if limit < 16 or output_size - limit > _MAX_REPAIR_TAIL:
        return None
    with source.open("rb") as original, repaired.open("rb") as result:
        header = result.read(16)
        original.seek(16)
        offset = 16
        while offset < limit:
            size = min(64 * 1024, limit - offset)
            if original.read(size) != result.read(size):
                break
            offset += size
        result.seek(offset)
        tail = result.read(_MAX_REPAIR_TAIL + 1)
    if len(tail) > _MAX_REPAIR_TAIL:
        return None
    return _RecordingRepair(digest, report, header, offset, tail)


def _apply_recording_repair(copied: Path, repair: _RecordingRepair) -> None:
    with tempfile.TemporaryDirectory(prefix=".demo-compat-", dir=copied.parent) as directory:
        candidate = Path(directory) / "candidate.dem"
        copy_writable_demo(copied, candidate)
        with candidate.open("r+b") as writer:
            writer.write(repair.header)
            writer.seek(repair.offset)
            writer.write(repair.tail)
            writer.truncate()
        if demo_sha256(candidate) != repair.report.playback_sha256:
            raise RuntimeError("Recording repair does not match the verified playback Demo")
        os.replace(candidate, copied)


def ensure_recording_copy_compatible(
    source: Path, copied: Path, source_sha256: str,
) -> DemoCompatibilityEnsureResult:
    """Reuse an audit only for a byte-identical session copy of the verified DEM."""
    global _recent_repair
    if copied.samefile(source):
        raise ValueError("Recording needs an independent Demo copy")
    fingerprint = _fingerprint(source)
    hit = _lookup(source, fingerprint)
    identical = demo_sha256(copied) == source_sha256
    if identical and hit is not None and hit.report.playback_sha256 == source_sha256:
        return hit
    repair = _recent_repair
    if identical and repair is not None and repair.source_sha256 == source_sha256:
        _apply_recording_repair(copied, repair)
        return DemoCompatibilityEnsureResult(report=repair.report, cached=True)

    # Old receipts have no verified digest. Alias/chroma edits also require a
    # fresh audit. Never rewrite the original or cache ephemeral job paths.
    report = _repair_compatibility_in_place(copied, allow_truncated_packet_tail=True)
    if report.playback_sha256 and _fingerprint(source) == fingerprint:
        if report.playback_sha256 == source_sha256:
            _record_result(source, report, fingerprint=fingerprint)
        elif identical and report.outcome == "repaired":
            _recent_repair = _recording_repair(source, copied, source_sha256, report)
    return DemoCompatibilityEnsureResult(report=report, cached=False)


def _repair_compatibility_in_place(source: Path, **options: Any) -> PlaybackDemoReport:
    """Publish event and entity fixes together; failed audits leave the input intact."""
    before = _fingerprint(source)
    with tempfile.TemporaryDirectory(prefix=".demo-compat-", dir=source.parent) as directory:
        candidate = Path(directory) / "candidate.dem"
        copy_writable_demo(source, candidate)
        report = repair_demo_in_place(candidate, **options)
        phase = repair_terminal_phase_in_place(candidate)
        report = replace(
            report,
            outcome="repaired" if phase.rewritten_fields else report.outcome,
            patch_id=(report.patch_id + "+suppress-terminal-game-phase-5"
                      if phase.rewritten_fields else report.patch_id),
            terminal_phase_checked=True,
            playback_sha256=phase.playback_sha256,
            rewritten_terminal_phase_fields=phase.rewritten_fields,
            remaining_terminal_phase_fields=0,
            first_tick=min(tick for tick in (report.first_tick, phase.first_tick) if tick is not None)
                if report.first_tick is not None or phase.first_tick is not None else None,
            last_tick=max(tick for tick in (report.last_tick, phase.last_tick) if tick is not None)
                if report.last_tick is not None or phase.last_tick is not None else None,
        )
        if _fingerprint(source) != before:
            raise RuntimeError("demo source changed during compatibility repair")
        if report.outcome == "repaired":
            os.replace(candidate, source)
        if phase.rewritten_fields:
            logger.info(
                "Suppressed demo terminal rules phase: path=%s fields=%d ticks=%s..%s",
                source, phase.rewritten_fields, phase.first_tick, phase.last_tick,
            )
        return report


def ensure_demo_compatible(
    source_path: os.PathLike[str] | str,
    *,
    allow_truncated_packet_tail: bool = True,
) -> DemoCompatibilityEnsureResult:
    """Classify/repair a demo once, then cache its content fingerprint.

    By default, the narrowly validated CS2-unfinalized demo shape is finalized
    atomically before downstream parsing. Generic truncated packets remain hard
    failures. Strict callers can explicitly disable terminal recovery.
    """

    source = Path(source_path).resolve(strict=True)
    if not source.is_file() or source.suffix.lower() != ".dem":
        raise FileNotFoundError(f"Demo file not found: {source}")
    key = _path_key(source)
    fingerprint = _fingerprint(source)
    cache_path = _cache_path()

    with _cache_lock:
        cache = _load_cache(cache_path)
        hit = _cached_result(cache, key, fingerprint)
        if hit is not None:
            return hit
        path_lock = _path_locks.setdefault(key, threading.Lock())

    with path_lock:
        fingerprint = _fingerprint(source)
        with _cache_lock:
            cache = _load_cache(cache_path)
            hit = _cached_result(cache, key, fingerprint)
            if hit is not None:
                return hit

        repair_options = (
            {"allow_truncated_packet_tail": True}
            if allow_truncated_packet_tail
            else {}
        )
        report = _repair_compatibility_in_place(source, **repair_options)
        if report.recovered_unfinalized_demo:
            logger.warning(
                "Recovered unfinalized demo terminal metadata after compatibility patches: "
                "path=%s discarded_tail_bytes=%d removed_type138=%d "
                "removed_win_panel=%d",
                source,
                report.discarded_truncated_packet_bytes,
                report.removed_messages,
                report.removed_win_panel_events,
            )
        _record_result(source, report)
        return DemoCompatibilityEnsureResult(report=report, cached=False)
