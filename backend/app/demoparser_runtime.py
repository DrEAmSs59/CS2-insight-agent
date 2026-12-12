"""Validate the patched Rust demoparser runtime required by replay playback."""

from __future__ import annotations

import json
import sys
from importlib import metadata
from typing import Any

_RELEASE_VERSION = "0.41.4+cs2insight11"
_TRAJECTORY_VERSION = "0.41.4+cs2insight12"


def _required_version() -> str:
    # Only a development venv may opt in by installing the local wheel.
    # Embedded desktop Python must always validate the pinned release.
    if sys.prefix != sys.base_prefix:
        try:
            if metadata.version("demoparser2") == _TRAJECTORY_VERSION:
                return _TRAJECTORY_VERSION
        except metadata.PackageNotFoundError:
            pass  # inspect_demoparser_runtime reports the missing package.
    return _RELEASE_VERSION


REQUIRED_DEMOPARSER_VERSION = _required_version()
REQUIRED_CPU_REVISION = "demotracer-21f6a9b-insight-cpu1-fixed8"
REQUIRED_DEMOPARSER_METHODS = (
    "decode_smoke_voxel_journal",
    "write_replay_parquet",
    "read_replay_parquet_round",
    "read_replay_parquet_round_binary",
    "cpu_runtime_revision",
)


def inspect_demoparser_runtime() -> dict[str, Any]:
    """Return a stable capability report without raising import errors."""
    installed_version: str | None = None
    import_error: str | None = None
    methods = REQUIRED_DEMOPARSER_METHODS
    if REQUIRED_DEMOPARSER_VERSION == _TRAJECTORY_VERSION:
        methods += ("parse_grenade_trajectories", "parse_radar_intel")
    missing_methods = list(methods)
    cpu_revision: str | None = None
    try:
        installed_version = metadata.version("demoparser2")
        from demoparser2 import DemoParser

        missing_methods = [
            method
            for method in methods
            if not callable(getattr(DemoParser, method, None))
        ]
        if callable(getattr(DemoParser, "cpu_runtime_revision", None)):
            cpu_revision = DemoParser.cpu_runtime_revision()
    except Exception as exc:  # noqa: BLE001 - report the exact broken runtime
        import_error = f"{type(exc).__name__}: {exc}"

    return {
        "ready": (
            import_error is None
            and installed_version == REQUIRED_DEMOPARSER_VERSION
            and not missing_methods
            and cpu_revision == REQUIRED_CPU_REVISION
        ),
        "installed_version": installed_version,
        "required_version": REQUIRED_DEMOPARSER_VERSION,
        "cpu_revision": cpu_revision,
        "required_cpu_revision": REQUIRED_CPU_REVISION,
        "missing_methods": missing_methods,
        "import_error": import_error,
    }


def require_demoparser_runtime() -> dict[str, Any]:
    """Fail startup instead of silently degrading the Rust replay pipeline."""
    report = inspect_demoparser_runtime()
    if report["ready"]:
        return report
    installed = report["installed_version"] or "not installed"
    missing = ", ".join(report["missing_methods"]) or "none"
    detail = f"; import error: {report['import_error']}" if report["import_error"] else ""
    raise RuntimeError(
        "Incompatible demoparser2 runtime. "
        f"Required {REQUIRED_DEMOPARSER_VERSION}, installed {installed}; "
        f"CPU revision: {report['cpu_revision']} (required {REQUIRED_CPU_REVISION}); "
        f"missing Rust methods: {missing}{detail}. "
        "Run packaging/demoparser-lean/setup-backend-dev.ps1 from the repository root."
    )


def main() -> int:
    report = require_demoparser_runtime()
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
