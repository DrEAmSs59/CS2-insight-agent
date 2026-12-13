import os
import sys
from dataclasses import replace

import pytest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import demo_compat_service as service
from app.demo_playback_compat import PATCH_ID, PATCH_REVISION, PlaybackDemoReport
from app.demo_terminal_phase import TerminalPhaseResult


@pytest.fixture(autouse=True)
def stub_entity_parser(monkeypatch):
    # Synthetic packet fixtures do not contain real entity serializers.
    monkeypatch.setattr(service, "repair_terminal_phase_in_place", lambda _path: TerminalPhaseResult(0, None, None))
    monkeypatch.setattr(service, "_recent_repair", None)


def _clean_report() -> PlaybackDemoReport:
    return PlaybackDemoReport(
        schema_version=1,
        outcome="clean",
        patch_id=PATCH_ID,
        patch_revision=PATCH_REVISION,
        removed_messages=0,
        changed_frames=0,
        first_tick=None,
        last_tick=None,
        max_per_frame=0,
        remaining_selected_messages=0,
    )


def _varint(value: int) -> bytes:
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        out.append(byte | (0x80 if value else 0))
        if not value:
            return bytes(out)


def _frame(command: int, tick: int, payload: bytes, *, declared_size=None) -> bytes:
    size = len(payload) if declared_size is None else declared_size
    return _varint(command) + _varint(tick) + _varint(size) + payload


def test_session_copy_reuse_requires_verified_content_on_both_sides(monkeypatch, tmp_path):
    source = tmp_path / "original.dem"
    copied = tmp_path / "source.dem"
    data = b"A" * service._EDGE_BYTES + b"x" + b"B" * service._EDGE_BYTES
    changed = data.replace(b"x", b"y")
    source.write_bytes(data)
    copied.write_bytes(data)
    cache = tmp_path / "compat.json"
    monkeypatch.setattr(service, "_cache_path", lambda: cache)
    calls = []

    def audit(candidate, **options):
        assert candidate != source
        calls.append(candidate)
        return _clean_report()

    monkeypatch.setattr(service, "repair_demo_in_place", audit)
    monkeypatch.setattr(service, "repair_terminal_phase_in_place",
                        lambda path: TerminalPhaseResult(0, None, None, service.demo_sha256(path)))
    # A legacy record can be upgraded only by rechecking a private copy.
    service._record_result(source, replace(_clean_report(), terminal_phase_checked=True))
    digest = service.demo_sha256(source)
    assert not service.ensure_recording_copy_compatible(source, copied, digest).cached
    assert service.ensure_recording_copy_compatible(source, copied, digest).cached
    assert len(calls) == 1

    # Same size and identical edge blocks, different session bytes.
    copied.write_bytes(changed)
    assert not service.ensure_recording_copy_compatible(source, copied, digest).cached
    assert source.read_bytes() == data
    assert service.ensure_demo_compatible(source).report.playback_sha256 == digest
    assert len(service._load_cache(cache)["records"]) == 1

    # A source changed in the middle with restored mtime must miss too.
    stat = source.stat()
    source.write_bytes(changed)
    os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    new_digest = service.demo_sha256(source)
    assert not service.ensure_recording_copy_compatible(source, copied, new_digest).cached
    assert service.ensure_recording_copy_compatible(source, copied, new_digest).cached
    assert len(calls) == 3


def test_recording_replays_only_a_verified_bounded_repair(monkeypatch, tmp_path):
    source = tmp_path / "raw.dem"
    raw = b"PBDEMS2\0" + bytes(8) + b"x" * (2 * service._EDGE_BYTES + 65536) + b"end"
    source.write_bytes(raw)
    digest = service.demo_sha256(source)
    cache = tmp_path / "compat.json"
    monkeypatch.setattr(service, "_cache_path", lambda: cache)
    monkeypatch.setattr(service, "repair_demo_in_place", lambda path, **kw: _clean_report())
    calls = []

    def terminal(path):
        calls.append(path)
        data = path.read_bytes()
        path.write_bytes(data[:8] + b"modified" + data[16:-3] + b"!")
        return TerminalPhaseResult(1, 50, 50, service.demo_sha256(path))

    monkeypatch.setattr(service, "repair_terminal_phase_in_place", terminal)
    with pytest.raises(ValueError, match="independent"):
        service.ensure_recording_copy_compatible(source, source, digest)
    a, b = tmp_path / "first.dem", tmp_path / "second.dem"
    a.write_bytes(raw)
    first = service.ensure_recording_copy_compatible(source, a, digest)
    b.write_bytes(raw)
    second = service.ensure_recording_copy_compatible(source, b, digest)
    assert not first.cached and second.cached and first.report == second.report
    assert len(calls) == 1 and a.read_bytes() == b.read_bytes()
    assert len(service._recent_repair.tail) <= 65536 and not cache.exists()

    # An edited session must not inherit the original's terminal repair.
    middle = len(raw) // 2
    b.write_bytes(raw[:middle] + b"y" + raw[middle + 1:])
    assert not service.ensure_recording_copy_compatible(source, b, digest).cached
    assert len(calls) == 2 and b.read_bytes()[middle] == ord("y")
    b.write_bytes(raw)
    service._recent_repair = replace(service._recent_repair, tail=b"corrupt")
    with pytest.raises(RuntimeError, match="verified playback"):
        service.ensure_recording_copy_compatible(source, b, digest)
    assert b.read_bytes() == source.read_bytes() == raw


def test_independent_baselines_reuse_verified_repair_but_strict_reads_recheck(monkeypatch, tmp_path):
    raw = b"PBDEMS2\0" + bytes(8) + b"payload"
    source = tmp_path / "original.dem"
    source.write_bytes(raw)
    audits = []
    monkeypatch.setattr(service, "_cache_path", lambda: tmp_path / "compat.json")

    def audit(path, **options):
        audits.append(options.get("allow_truncated_packet_tail"))
        return _clean_report()

    def terminal(path):
        path.write_bytes(path.read_bytes()[:-1] + b"!")
        return TerminalPhaseResult(1, 50, 50, service.demo_sha256(path))

    monkeypatch.setattr(service, "repair_demo_in_place", audit)
    monkeypatch.setattr(service, "repair_terminal_phase_in_place", terminal)
    first = service.ensure_compatible_baseline(source, tmp_path / "first")
    second = service.ensure_compatible_baseline(source, tmp_path / "second")
    assert audits == [True]
    assert first != second and first.read_bytes() == second.read_bytes() == raw[:-1] + b"!"
    service.ensure_compatible_baseline(source, tmp_path / "strict", allow_truncated_packet_tail=False)
    assert audits == [True, False]
    assert source.read_bytes() == raw


def test_recording_skips_repairs_over_the_memory_budget(monkeypatch, tmp_path):
    source, repaired = tmp_path / "raw.dem", tmp_path / "fixed.dem"
    source.write_bytes(bytes(16 + service._MAX_REPAIR_TAIL + 1))
    repaired.write_bytes(bytes(16) + b"x" + bytes(service._MAX_REPAIR_TAIL))
    assert service._recording_repair(source, repaired, service.demo_sha256(source), _clean_report()) is None


def test_ensure_demo_compatible_persists_and_reuses_fingerprint(monkeypatch, tmp_path: Path):
    source = tmp_path / "match.dem"
    source.write_bytes(b"demo-bytes")
    cache = tmp_path / "compat-cache.json"
    calls: list[Path] = []

    def fake_repair(path, **_kwargs):
        calls.append(Path(path))
        return _clean_report()

    monkeypatch.setattr(service, "_cache_path", lambda: cache)
    monkeypatch.setattr(service, "repair_demo_in_place", fake_repair)

    first = service.ensure_demo_compatible(source)
    second = service.ensure_demo_compatible(source)

    assert first.cached is False
    assert second.cached is True
    assert len(calls) == 1
    assert calls[0] != source.resolve()
    assert source.read_bytes() == b"demo-bytes"
    assert cache.is_file()


def test_ensure_demo_compatible_invalidates_when_file_changes(monkeypatch, tmp_path: Path):
    source = tmp_path / "match.dem"
    source.write_bytes(b"first")
    calls = 0

    def fake_repair(_path, **_kwargs):
        nonlocal calls
        calls += 1
        return _clean_report()

    monkeypatch.setattr(service, "_cache_path", lambda: tmp_path / "cache.json")
    monkeypatch.setattr(service, "repair_demo_in_place", fake_repair)

    service.ensure_demo_compatible(source)
    source.write_bytes(b"second-version")
    result = service.ensure_demo_compatible(source)

    assert result.cached is False
    assert calls == 2


def test_terminal_recovery_is_default_but_can_be_strict(monkeypatch, tmp_path: Path):
    source = tmp_path / "match.dem"
    source.write_bytes(b"demo-bytes")
    ensure_options: list[bool] = []

    def fake_repair(_path, *, allow_truncated_packet_tail=False):
        ensure_options.append(allow_truncated_packet_tail)
        return _clean_report()

    monkeypatch.setattr(service, "_cache_path", lambda: tmp_path / "cache.json")
    monkeypatch.setattr(service, "repair_demo_in_place", fake_repair)

    service.ensure_demo_compatible(source)

    source.write_bytes(b"changed-demo-bytes")
    service.ensure_demo_compatible(source, allow_truncated_packet_tail=False)

    assert ensure_options == [True, False]


def test_recovered_terminal_tail_is_cached_after_atomic_finalization(
    monkeypatch,
    tmp_path: Path,
):
    source = tmp_path / "unfinalized.dem"
    recovery_message = b"\x12\x05spawn"
    recovery_handle = b"\x0a\x04\x08\x01\x10\x01"
    source_bytes = (
        b"PBDEMS2\x00"
        + b"\x00" * 8
        + _frame(1, (1 << 32) - 1, b"header")
        + _frame(18, (1 << 32) - 1, recovery_message)
        + _frame(18, (1 << 32) - 1, recovery_handle)
        + _frame(7, 42, b"")
        + _frame(7, 43, b"partial", declared_size=12)
    )
    source.write_bytes(source_bytes)
    monkeypatch.setattr(service, "_cache_path", lambda: tmp_path / "cache.json")

    first = service.ensure_demo_compatible(
        source,
        allow_truncated_packet_tail=True,
    )
    second = service.ensure_demo_compatible(source)

    assert first.cached is False
    assert first.report.outcome == "repaired"
    assert first.report.recovered_unfinalized_demo is True
    assert second.cached is True
    assert second.report == first.report
    assert source.read_bytes() != source_bytes


def test_compatible_baseline_repairs_once_and_never_mutates_original(
    monkeypatch,
    tmp_path: Path,
):
    source = tmp_path / "library" / "match.dem"
    source.parent.mkdir()
    source_bytes = b"ORIGINAL-DEMO"
    source.write_bytes(source_bytes)
    cache_dir = tmp_path / "cache"
    calls: list[Path] = []

    def fake_repair(path, **_kwargs):
        candidate = Path(path)
        calls.append(candidate)
        candidate.write_bytes(candidate.read_bytes() + b"-COMPAT")
        return replace(_clean_report(), outcome="repaired")

    monkeypatch.setattr(service, "_cache_path", lambda: tmp_path / "compat-cache.json")
    monkeypatch.setattr(service, "repair_demo_in_place", fake_repair)

    first = service.ensure_compatible_baseline(source, cache_dir)
    second = service.ensure_compatible_baseline(source, cache_dir)

    assert first == second
    assert first.parent == cache_dir.resolve()
    assert first.read_bytes() == source_bytes + b"-COMPAT"
    assert source.read_bytes() == source_bytes
    assert len(calls) == 1
    assert first.with_suffix(".json").is_file()


def test_baseline_ownership_survives_migration_and_protects_last_copy(monkeypatch, tmp_path):
    import asyncio
    from app import demo_cache
    from app.demo_db import DemoDB
    from app.env_utils import AppConfig

    monkeypatch.setenv("CS2_INSIGHT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CS2_INSIGHT_CONFIG", str(tmp_path / "config.json"))
    old, new = tmp_path / "old", tmp_path / "new"
    config = AppConfig(demo_cache_directory=str(old))
    monkeypatch.setattr(demo_cache, "load_config", lambda: config)
    monkeypatch.setattr(demo_cache, "save_config", lambda cfg: None)
    monkeypatch.setattr(service, "_cache_path", lambda: tmp_path / "compat-cache.json")
    monkeypatch.setattr(service, "repair_demo_in_place", lambda path, **kwargs: _clean_report())
    source, missing = tmp_path / "source.dem", tmp_path / "missing.dem"
    source.write_bytes(b"source")
    missing.write_bytes(b"only copy")
    first = service.ensure_compatible_baseline(source, old)
    second = service.ensure_compatible_baseline(missing, old)
    missing.unlink()
    unrelated = old / ".skin-compat-v1-unknown.json"
    unrelated.write_bytes(b"\xff")
    unrelated.with_suffix(".dem").write_bytes(b"unrelated")
    status = demo_cache.cache_status_payload(cache_rows=[])
    assert (status["file_count"], status["baseline_count"]) == (4, 2)
    assert status["total_bytes"] == sum(
        path.stat().st_size for demo in [first, second] for path in (demo, demo.with_suffix(".json"))
    )

    async def scenario():
        db = DemoDB(tmp_path / "db.sqlite")
        await db.init_db()
        await db.add_demo(str(source), status="done")
        working = await demo_cache.ensure_row_cached(db, await db.get_demo_by_path(str(source)))
        duplicate = service.ensure_compatible_baseline(working, old)
        migrated = await demo_cache.migrate_demo_cache_root(db, str(new))
        assert (migrated["moved"], migrated["skipped"]) == (5, 2)
        assert not duplicate.exists() and not (new / duplicate.name).exists()
        assert (new / working.name).read_bytes() == b"source"
        assert not first.exists() and not second.exists()
        assert unrelated.with_suffix(".dem").read_bytes() == b"unrelated"
        assert unrelated.read_bytes() == b"\xff"
        assert demo_cache.cache_status_payload(cache_rows=[])["baseline_count"] == 2
        assert service.ensure_compatible_baseline(source, new) == new / first.name
        result = await demo_cache.clear_demo_cache(db)
        assert (result["removed_files"], result["protected_demos"]) == (3, 1)
        assert source.read_bytes() == b"source" and not (new / first.name).exists()
        assert (new / second.name).read_bytes() == b"only copy"
        assert demo_cache.cache_status_payload(cache_rows=[])["baseline_count"] == 1

    asyncio.run(scenario())


def test_readonly_playback_reuses_verified_copy_and_preserves_source(monkeypatch, tmp_path):
    import stat
    source = tmp_path / "original.dem"
    source.write_bytes(b"original")
    source.chmod(stat.S_IREAD)
    calls = []

    def repair(candidate, **_options):
        assert not candidate.samefile(source)
        assert candidate.stat().st_mode & stat.S_IWUSR
        calls.append(candidate)
        candidate.write_bytes(b"repaired")
        return replace(_clean_report(), outcome="repaired")

    monkeypatch.setattr(service, "resolve_demo_cache_root", lambda: tmp_path / "copies")
    monkeypatch.setattr(service, "_cache_path", lambda: tmp_path / "cache.json")
    monkeypatch.setattr(service, "repair_demo_in_place", repair)
    try:
        working, first = service.compatible_demo_for_read(source)
        again, second = service.compatible_demo_for_read(source)
        assert not first.cached and second.cached and again == working
        assert service.compatible_demo_for_read(working)[0] == working
        assert len(calls) == 1 and working.read_bytes() == b"repaired"
        assert source.read_bytes() == b"original" and not source.stat().st_mode & stat.S_IWUSR
    finally:
        source.chmod(stat.S_IWRITE | stat.S_IREAD)


def test_compatible_baseline_invalidates_when_original_changes(monkeypatch, tmp_path: Path):
    source = tmp_path / "match.dem"
    source.write_bytes(b"FIRST")
    cache_dir = tmp_path / "cache"
    calls = 0

    def fake_repair(path, **_kwargs):
        nonlocal calls
        calls += 1
        candidate = Path(path)
        candidate.write_bytes(candidate.read_bytes() + b"-COMPAT")
        return replace(_clean_report(), outcome="repaired")

    monkeypatch.setattr(service, "_cache_path", lambda: tmp_path / "compat-cache.json")
    monkeypatch.setattr(service, "repair_demo_in_place", fake_repair)

    first = service.ensure_compatible_baseline(source, cache_dir)
    source.write_bytes(b"SECOND-VERSION")
    second = service.ensure_compatible_baseline(source, cache_dir)

    assert first != second
    assert first.read_bytes() == b"FIRST-COMPAT"
    assert second.read_bytes() == b"SECOND-VERSION-COMPAT"
    assert calls == 2


def test_compatible_baseline_failure_publishes_nothing(monkeypatch, tmp_path: Path):
    source = tmp_path / "match.dem"
    source_bytes = b"ORIGINAL"
    source.write_bytes(source_bytes)
    cache_dir = tmp_path / "cache"

    def broken_repair(_path, **_kwargs):
        raise RuntimeError("repair failed")

    monkeypatch.setattr(service, "_cache_path", lambda: tmp_path / "compat-cache.json")
    monkeypatch.setattr(service, "repair_demo_in_place", broken_repair)

    try:
        service.ensure_compatible_baseline(source, cache_dir)
    except RuntimeError as exc:
        assert str(exc) == "repair failed"
    else:
        raise AssertionError("baseline construction must fail closed")

    assert source.read_bytes() == source_bytes
    assert not list(cache_dir.glob(".skin-compat-v*.dem"))
    assert not list(cache_dir.glob(".skin-compat-build-*.dem"))


def test_phase_failure_rolls_back_event_patch_and_is_not_cached(monkeypatch, tmp_path):
    source = tmp_path / "match.dem"
    source.write_bytes(b"ORIGINAL")
    cache = tmp_path / "compat-cache.json"
    monkeypatch.setattr(service, "_cache_path", lambda: cache)

    def patch_events(path, **_options):
        path.write_bytes(b"EVENTS-REMOVED")
        return replace(_clean_report(), outcome="repaired", removed_win_panel_events=1)

    def reject_phase(_path):
        raise ValueError("unsupported serializer")

    monkeypatch.setattr(service, "repair_demo_in_place", patch_events)
    monkeypatch.setattr(service, "repair_terminal_phase_in_place", reject_phase)
    with pytest.raises(ValueError, match="unsupported serializer"):
        service.ensure_demo_compatible(source)
    assert source.read_bytes() == b"ORIGINAL"
    assert not cache.exists()
    assert list(tmp_path.iterdir()) == [source]


def test_phase_only_repair_is_persisted_and_cached(monkeypatch, tmp_path):
    source = tmp_path / "match.dem"
    source.write_bytes(b"EVENT-ALREADY-REMOVED")
    cache = tmp_path / "compat-cache.json"
    monkeypatch.setattr(service, "_cache_path", lambda: cache)
    monkeypatch.setattr(service, "repair_demo_in_place", lambda *_args, **_kwargs: _clean_report())
    calls = []

    def patch_phase(path):
        calls.append(path)
        path.write_bytes(b"PHASE-REPAIRED")
        return TerminalPhaseResult(2, 141862, 142081)

    monkeypatch.setattr(service, "repair_terminal_phase_in_place", patch_phase)
    first = service.ensure_demo_compatible(source)
    second = service.ensure_demo_compatible(source)
    assert source.read_bytes() == b"PHASE-REPAIRED"
    assert first.report.outcome == "repaired"
    assert first.report.terminal_phase_checked
    assert first.report.rewritten_terminal_phase_fields == 2
    assert (first.report.first_tick, first.report.last_tick) == (141862, 142081)
    assert second.cached and second.report == first.report
    assert len(calls) == 1


def test_legacy_cache_and_baseline_revision_are_invalidated(monkeypatch, tmp_path):
    import json
    from dataclasses import asdict

    source = tmp_path / "match.dem"
    source.write_bytes(b"OLD-COMPATIBLE-DEMO")
    cache = tmp_path / "compat-cache.json"
    monkeypatch.setattr(service, "_cache_path", lambda: cache)
    fingerprint = service._fingerprint(source)
    cache.write_text(json.dumps({"schema": 1, "records": {service._path_key(source): {
        "patch_revision": PATCH_REVISION - 1, "fingerprint": fingerprint,
        "report": asdict(_clean_report()),
    }}}), encoding="utf-8")
    calls = []
    monkeypatch.setattr(service, "repair_demo_in_place", lambda *_a, **_k: calls.append(1) or _clean_report())
    result = service.ensure_demo_compatible(source)
    assert not result.cached and result.report.terminal_phase_checked
    assert calls == [1]

    new_path, _, _ = service._baseline_paths(source, tmp_path, fingerprint, allow_truncated_packet_tail=True)
    monkeypatch.setattr(service, "PATCH_REVISION", PATCH_REVISION - 1)
    old_path, _, _ = service._baseline_paths(source, tmp_path, fingerprint, allow_truncated_packet_tail=True)
    assert old_path != new_path


def test_same_revision_without_entity_audit_cannot_be_cached(tmp_path):
    from dataclasses import asdict
    cache = {"records": {"key": {"patch_revision": PATCH_REVISION,
        "fingerprint": {}, "report": asdict(_clean_report())}}}
    assert service._cached_result(cache, "key", {}) is None
