"""Verified, versioned MapFX resources shared by recording and advanced playback."""
from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
import zlib
from pathlib import Path, PurePosixPath

from . import chroma_skybox_child as vpk
from . import mapfx_workshop as fx
from .env_utils import get_bundle_data_dir, get_data_dir

BASE_VERSION = "962468980372363211"
ROOTS = {"chroma_main_maps", "chroma_skybox_children", "map_materials", "weather_effects"}
_lock = threading.RLock()
_checked = None
_steam_session = None


class MapFxError(RuntimeError):
    pass


def _check_writable(root: Path) -> None:
    # Test real directory and file operations. os.access cannot check Windows ACLs.
    pointer = root / "active.json"
    if pointer.exists() and not os.access(pointer, os.W_OK):
        raise PermissionError(f"Read-only MapFX pointer: {pointer}")
    # A single mkdir avoids tempfile retrying denied names on Windows.
    probe = root / ("probe-" + uuid.uuid4().hex)
    probe.mkdir(parents=True)
    try:
        test = probe / "test"
        test.write_bytes(b"ok")
        # The pending active.json must also be writable directly in root.
        test.replace(probe.with_suffix(".tmp")).unlink()
    finally:
        shutil.rmtree(probe)


def storage() -> Path:
    """Pick a writable destination once per download, before starting SteamCMD."""
    preferred = get_bundle_data_dir() / "mapfx"
    try:
        _check_writable(preferred)
        return preferred
    except OSError as exc:
        fallback = get_data_dir() / "mapfx"
        if preferred == fallback or exc.errno == errno.ENOSPC:
            raise
        _check_writable(fallback)
        return fallback


def _asset_path(root: Path, key: str) -> Path:
    rel = PurePosixPath(key)
    if (not re.fullmatch(r"[a-z0-9_./-]+", key) or rel.as_posix() != key
            or len(rel.parts) < 2 or rel.parts[0] not in ROOTS
            or any(part.endswith(".") or Path(part).is_reserved() for part in rel.parts)
            or rel.suffix not in {".json", ".vpk", ".zip", ".xz", ".bin", ".vtex_c", ".vpcf_c",
                                  ".vmdl_c", ".vents_c", ".vmat_c", ".vpost_c", ".delta"}):
        raise MapFxError("Invalid MapFX resource path")
    return root.joinpath(*rel.parts)


def _catalog(raw: bytes) -> dict:
    index = json.loads(raw)
    if (str(index["app_id"]) != "730" or index["resource_root"] != "mapfx"
            or str(index["schema_version"]) != "1" or not isinstance(index["files"], dict)
            or not 1 <= len(index["files"]) <= 10000):
        raise MapFxError("Unsupported MapFX index")
    files = index["files"]
    if {name.split("/")[0] for name in files} != ROOTS:
        raise MapFxError("Incomplete MapFX index")
    if sum(spec["bytes"] for spec in files.values()) > 1024**3:
        raise MapFxError("MapFX resources are too large")
    return files


def _unpack(directory: Path, stage: Path, version: str, progress) -> str:
    """The outer volume is streamed. Only verified inline resources may be created."""
    header, _, entries = vpk._open_package(directory)
    entry = entries[fx.PACK_ENTRY]
    inline = entry.archive_index == vpk._INLINE_ARCHIVE_INDEX
    source = directory if inline else directory.with_name(f"{fx.ITEM_ID}_{entry.archive_index:03d}.vpk")
    if entry.length + entry.preload_size > 1024**3:
        raise MapFxError("MapFX package is too large")
    inner = stage / "mapfx.vpk"
    digest = hashlib.sha256(entry.preload)
    crc = zlib.crc32(entry.preload)
    with source.open("rb") as reader, inner.open("xb") as writer:
        reader.seek(entry.offset + (header.data_start if inline else 0))
        writer.write(entry.preload)
        remaining = entry.length
        while remaining:
            chunk = reader.read(min(remaining, 1024**2))
            if not chunk:
                raise MapFxError("Incomplete MapFX volume")
            digest.update(chunk)
            crc = zlib.crc32(chunk, crc)
            writer.write(chunk)
            remaining -= len(chunk)
    if crc != entry.crc32 or (version == BASE_VERSION and digest.hexdigest() != fx.PACK_SHA256):
        raise MapFxError("MapFX payload checksum mismatch")
    with inner.open("rb") as reader:
        if vpk._read_header(reader, file_size=inner.stat().st_size).tree_size > 4 * 1024**2:
            raise MapFxError("Oversized MapFX directory")
        header, _, entries = vpk._open_package(inner)
        index_entry = entries["mapfx/index.json"]
        if index_entry.length > 8 * 1024**2:
            raise MapFxError("Oversized MapFX index")
        raw = vpk._read_inline_entry(reader, header, index_entry)
        files = _catalog(raw)
        if set(entries) != {"addoninfo.txt", "mapfx/index.json"} | {"mapfx/" + k for k in files}:
            raise MapFxError("MapFX index mismatch")
        for i, (key, spec) in enumerate(files.items(), 1):
            path = _asset_path(stage, key)
            item = entries["mapfx/" + key]
            if item.length + item.preload_size != spec["bytes"] or item.length > 256 * 1024**2:
                raise MapFxError("Invalid MapFX resource size")
            data = vpk._read_inline_entry(reader, header, item)
            if hashlib.sha256(data).hexdigest() != spec["sha256"]:
                raise MapFxError("MapFX resource checksum mismatch")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as out:
                out.write(data)
            progress("extracting", int(100 * i / len(files)))
    inner.unlink()
    (stage / "index.json").write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def _verify(root: Path, checksum: str) -> None:
    raw = (root / "index.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != checksum:
        raise MapFxError("Invalid installed MapFX index")
    for key, spec in _catalog(raw).items():
        path = _asset_path(root, key)
        if path.is_symlink() or path.stat().st_size != spec["bytes"]:
            raise MapFxError("Incomplete MapFX installation")
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != spec["sha256"]:
                raise MapFxError("MapFX resource checksum mismatch")


def _read_install(pointer: Path, force: bool) -> tuple[Path, str]:
    global _checked
    raw = pointer.read_bytes()
    data = json.loads(raw)
    if not re.fullmatch(r"pack-[0-9a-f]{32}", data["directory"]) or not re.fullmatch(
            r"[1-9]\d{0,19}", data["manifest"]):
        raise MapFxError("Invalid MapFX version")
    root = pointer.parent / data["directory"]
    if not root.is_dir() or root.is_symlink() or root.is_junction():
        raise MapFxError("Missing MapFX directory")
    if force or not _checked or _checked[:2] != (root, raw) or time.monotonic() > _checked[2]:
        _checked = None
        _verify(root, data["index_sha256"])
        _checked = root, raw, time.monotonic() + 60
    return root, data["manifest"]


def installed(*, force=False) -> tuple[Path, str] | None:
    # Reads must work offline and on read-only installs. A successful update can
    # switch drives in either direction, so use the last published valid pointer.
    with _lock:
        candidates = []
        error = None
        for data_dir in dict.fromkeys((get_bundle_data_dir(), get_data_dir())):
            pointer = data_dir / "mapfx" / "active.json"
            try:
                candidates.append((pointer.stat().st_mtime_ns, pointer))
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError as exc:
                error = exc
        for _, pointer in sorted(candidates, key=lambda item: item[0], reverse=True):
            try:
                return _read_install(pointer, force)
            except (OSError, ValueError, KeyError, TypeError, MapFxError) as exc:
                error = exc
        if error is not None:
            raise MapFxError("MapFX 工坊资源包损坏，请在地图材质设置中修复。") from error
        return None


def install(directory: Path, version: str, progress, *, store: Path | None = None) -> None:
    """Publish one pointer only after all files pass. Active sessions keep their old paths."""
    parent = store if store is not None else storage()
    parent.mkdir(parents=True, exist_ok=True)
    name = "pack-" + uuid.uuid4().hex
    stage = parent / name
    stage.mkdir()
    pending = parent / (name + ".json")
    try:
        progress("extracting", 0)
        checksum = _unpack(directory, stage, version, progress)
        _verify(stage, checksum)
        pending.write_text(json.dumps({"directory": name, "manifest": version, "index_sha256": checksum}),
                           encoding="utf-8")
        with _lock:
            pending.replace(parent / "active.json")
    except BaseException:
        pending.unlink(missing_ok=True)
        shutil.rmtree(stage, ignore_errors=True)
        raise


def resource_root(cs2_path: str) -> Path:
    """A subscribed retail copy is read-only. Never extract into the game directory."""
    global _steam_session
    with _lock:
        active = installed()
        if active:
            return active[0]
        folder = fx._workshop_folder(cs2_path)
        if folder and fx.mapfx_status(cs2_path) == "ready":
            if _steam_session is None or _steam_session[0] != folder:
                temp = tempfile.TemporaryDirectory(dir=storage(), prefix="subscribed-")
                try:
                    _unpack(folder / f"{fx.ITEM_ID}_dir.vpk", Path(temp.name), BASE_VERSION, lambda *_: None)
                except Exception as exc:
                    temp.cleanup()
                    raise MapFxError("MapFX 工坊资源包解压失败，请重新下载。") from exc
                _steam_session = folder, temp
            return Path(_steam_session[1].name)
        raise MapFxError("请先在地图材质设置中下载 MapFX 工坊资源包。")
