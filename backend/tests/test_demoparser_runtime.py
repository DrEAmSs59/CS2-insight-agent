from __future__ import annotations

import pytest

from app import demoparser_runtime


@pytest.mark.parametrize("version", ["0.41.4+cs2insight11", "0.41.4+cs2insight12"])
def test_required_patched_runtime_is_ready(monkeypatch, version):
    import demoparser2

    class CompleteParser:
        decode_smoke_voxel_journal = staticmethod(lambda: None)
        write_replay_parquet = staticmethod(lambda: None)
        read_replay_parquet_round = staticmethod(lambda: None)
        read_replay_parquet_round_binary = staticmethod(lambda: None)
        cpu_runtime_revision = staticmethod(lambda: demoparser_runtime.REQUIRED_CPU_REVISION)

    monkeypatch.setattr(demoparser_runtime.sys, "prefix", "test-venv")
    monkeypatch.setattr(demoparser_runtime.metadata, "version", lambda _: version)
    monkeypatch.setattr(demoparser_runtime, "REQUIRED_DEMOPARSER_VERSION", demoparser_runtime._required_version())
    monkeypatch.setattr(demoparser2, "DemoParser", CompleteParser)
    if version == "0.41.4+cs2insight12":
        with pytest.raises(RuntimeError, match="parse_grenade_trajectories"):
            demoparser_runtime.require_demoparser_runtime()
        CompleteParser.parse_grenade_trajectories = staticmethod(lambda: None)
        with pytest.raises(RuntimeError, match="parse_radar_intel"):
            demoparser_runtime.require_demoparser_runtime()
        CompleteParser.parse_radar_intel = staticmethod(lambda: None)

    report = demoparser_runtime.require_demoparser_runtime()

    assert report["ready"] is True
    assert report["missing_methods"] == []


def test_embedded_python_stays_pinned_to_release(monkeypatch):
    monkeypatch.setattr(demoparser_runtime.sys, "prefix", demoparser_runtime.sys.base_prefix)
    monkeypatch.setattr(demoparser_runtime.metadata, "version", lambda _: "0.41.4+cs2insight12")
    assert demoparser_runtime._required_version() == "0.41.4+cs2insight11"


def test_stock_runtime_fails_with_setup_command(monkeypatch):
    import demoparser2

    class StockParser:
        pass

    monkeypatch.setattr(demoparser_runtime.metadata, "version", lambda _name: "0.41.4")
    monkeypatch.setattr(demoparser2, "DemoParser", StockParser)

    with pytest.raises(RuntimeError) as error:
        demoparser_runtime.require_demoparser_runtime()

    message = str(error.value)
    assert demoparser_runtime.REQUIRED_DEMOPARSER_VERSION in message
    assert "write_replay_parquet" in message
    assert "setup-backend-dev.ps1" in message


def test_matching_wheel_metadata_cannot_hide_stale_native_code(monkeypatch):
    import demoparser2

    class StaleParser:
        decode_smoke_voxel_journal = staticmethod(lambda: None)
        write_replay_parquet = staticmethod(lambda: None)
        read_replay_parquet_round = staticmethod(lambda: None)
        read_replay_parquet_round_binary = staticmethod(lambda: None)
        cpu_runtime_revision = staticmethod(lambda: "old-native-code")

    monkeypatch.setattr(demoparser_runtime.metadata, "version", lambda _: demoparser_runtime.REQUIRED_DEMOPARSER_VERSION)
    monkeypatch.setattr(demoparser2, "DemoParser", StaleParser)
    with pytest.raises(RuntimeError, match="old-native-code"):
        demoparser_runtime.require_demoparser_runtime()
