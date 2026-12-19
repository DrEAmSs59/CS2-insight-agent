"""Read lossless snow archives without changing the verified VPK payload bytes."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import lzma
from pathlib import Path, PurePosixPath
import re
import tarfile
import tempfile


class SnowAssetError(ValueError):
    pass


def safe_path(value: object) -> str:
    if (not isinstance(value, str) or not value or any(c in value for c in "\\:\0")
            or PurePosixPath(value).is_absolute() or str(PurePosixPath(value)) != value
            or any(p in {".", ".."} for p in value.split("/"))):
        raise SnowAssetError(f"unsafe snow resource path: {value!r}")
    return value


def payload_group(path: str) -> str:
    first = path.split("/")[0]
    return first if first.startswith("de_") else "shared"


def stored_payload(row: dict) -> tuple[str, int, str]:
    if "physics_delta" not in row:
        return row["payload_relative_path"], row["payload_size"], row["payload_sha256"]
    delta = row["physics_delta"]
    if (row.get("kind") != "main_world_physics_surfaces" or not isinstance(delta, dict)
            or delta.get("format") != "kv3-zstd-v1"):
        raise SnowAssetError("invalid snow physics delta declaration")
    return row["payload_relative_path"] + ".delta", delta["size"], delta["sha256"]


def declared_payloads(main: dict, visuals: dict) -> dict[str, tuple[int, str]]:
    declared: dict[str, tuple[int, str]] = {}
    if main.get("schema_version") != 2 or visuals.get("schema_version") != 1:
        raise SnowAssetError("unsupported snow manifest schema")
    for name, profile in main["maps"].items():
        variants = profile.get("source_variants", [])
        if (not isinstance(variants, list)
                or any(not isinstance(v, dict) or "source_variants" in v for v in variants)):
            raise SnowAssetError(f"invalid snow source variants: {name}")
        rows = [stored_payload(r)
                for version in [profile, *variants] for r in version["loose_outer_replacements"]]
        rows += [(r["payload"], r["size"], r["sha256"]) for r in visuals["maps"][name]]
        mesh = profile.get("snow_ground", {}).get("demo_footsteps")
        if mesh is not None:
            rows.append((f"{name}/demo_footsteps.gz", mesh["size"], mesh["sha256"]))
        for path, size, digest in rows:
            path = safe_path(path)
            if (isinstance(size, bool) or not isinstance(size, int) or not 0 <= size <= 64 * 1024 * 1024
                    or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
                raise SnowAssetError(f"invalid snow payload identity: {path}")
            if path in declared and declared[path] != (size, digest):
                raise SnowAssetError(f"conflicting snow payload identity: {path}")
            declared[path] = (size, digest)
    return declared


def _verified_file(root: Path, relative: str) -> Path:
    candidate = root / safe_path(relative)
    if candidate.is_symlink() or not candidate.resolve().is_relative_to(root) or not candidate.is_file():
        raise SnowAssetError(f"missing or unsafe snow resource: {relative}")
    return candidate


@contextmanager
def snow_payload_root(assets_dir: Path, map_name: str | None = None):
    """Materialize only the selected map and shared assets, then remove the temp copy.

    Loose development resources remain supported. Compressed resources are always
    authoritative when declared, so stale loose files cannot mask archive damage.
    """
    root = Path(assets_dir).resolve()
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        yield root
        return
    main_bytes = manifest_path.read_bytes()
    main = json.loads(main_bytes)
    storage = main.get("payload_archives")
    if storage is None:
        yield root
        return
    if not isinstance(storage, dict) or storage.get("format") != "tar.xz":
        raise SnowAssetError("unsupported snow archive format")
    visual_bytes = (root / "visuals.json").read_bytes()
    declared = declared_payloads(main, json.loads(visual_bytes))
    groups = storage.get("groups")
    expected_groups = {payload_group(path) for path in declared}
    if not isinstance(groups, dict) or set(groups) != expected_groups:
        raise SnowAssetError("snow archive groups do not match the manifests")
    if map_name is not None and map_name not in main["maps"]:
        raise SnowAssetError(f"missing snow map: {map_name}")
    selected = expected_groups if map_name is None else {map_name, "shared"} & expected_groups
    with tempfile.TemporaryDirectory(prefix="cs2-insight-snow-") as temporary:
        output = Path(temporary)
        (output / "manifest.json").write_bytes(main_bytes)
        (output / "visuals.json").write_bytes(visual_bytes)
        for group in sorted(selected):
            spec = groups[group]
            expected = {path: identity for path, identity in declared.items() if payload_group(path) == group}
            if (not isinstance(spec, dict) or spec.get("entry_count") != len(expected)
                    or spec.get("relative_path") != f"archives/{group}.tar.xz"):
                raise SnowAssetError(f"snow archive entry count mismatch: {group}")
            archive_path = _verified_file(root, spec.get("relative_path"))
            try:
                with archive_path.open("rb") as stream:
                    if (archive_path.stat().st_size != spec.get("size")
                            or hashlib.file_digest(stream, "sha256").hexdigest() != spec.get("sha256")):
                        raise SnowAssetError(f"snow archive integrity mismatch: {group}")
                    stream.seek(0)
                    seen: set[str] = set()
                    with tarfile.open(fileobj=stream, mode="r|xz") as archive:
                        for member in archive:
                            path = safe_path(member.name)
                            if not member.isfile() or member.issparse() or path not in expected or path in seen:
                                raise SnowAssetError(f"unexpected snow archive member: {path}")
                            size, digest = expected[path]
                            if member.size != size:
                                raise SnowAssetError(f"snow payload size mismatch: {path}")
                            with archive.extractfile(member) as payload:
                                data = payload.read(size + 1)
                            if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
                                raise SnowAssetError(f"snow payload integrity mismatch: {path}")
                            target = output / path
                            target.parent.mkdir(parents=True, exist_ok=True)
                            target.write_bytes(data)
                            seen.add(path)
                    if seen != set(expected):
                        raise SnowAssetError(f"missing snow archive members: {group}")
            except (tarfile.TarError, lzma.LZMAError, EOFError) as exc:
                raise SnowAssetError(f"unable to decode snow archive: {group}") from exc
        yield output
