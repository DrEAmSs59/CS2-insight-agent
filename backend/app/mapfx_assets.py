"""Verified, versioned MapFX resources shared by recording and advanced playback."""
from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from . import mapfx_workshop as fx
from .env_utils import get_bundle_data_dir, get_data_dir
from .mapfx_workshop import MapFxError, ROOTS, _asset_path, _catalog

logger = logging.getLogger(__name__)
_lock = threading.RLock()
_checked = None
_steam_session = None
_readers = threading.local()
_PACK = re.compile(r"pack-[0-9a-f]{32}")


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


def _unpack(directory: Path, stage: Path, version: str, progress) -> str:
    if not re.fullmatch(r"[1-9]\d{0,19}", version):
        raise MapFxError("Invalid MapFX manifest")
    return fx.read_pack(directory, stage, progress)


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
    if not _PACK.fullmatch(data["directory"]) or not re.fullmatch(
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
            except (OSError, ValueError, KeyError, TypeError, RecursionError, MapFxError) as exc:
                error = exc
        if error is not None:
            raise MapFxError("MapFX 工坊资源包损坏，请在地图材质设置中修复。") from error
        return None


@contextmanager
def resource_session():
    """Keep one version available for the whole synchronous resource-consuming operation."""
    if getattr(_readers, "current", None) is not None:
        yield
        return
    session = _readers.current = {}
    try:
        yield
    finally:
        del _readers.current
        if "index" in session:
            session["index"].close()


def _pin(root: Path):
    # Windows readers open without FILE_SHARE_DELETE. Renaming the index to
    # retire the pack therefore fails until all readers (including other processes) exit.
    handle = (root / "index.json").open("rb")
    if os.name != "nt":
        import fcntl
        try:
            fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            raise
    return handle


def _retire(index: Path, marker: Path) -> None:
    if os.name == "nt":
        index.rename(marker)
    else:
        import fcntl
        with index.open("rb") as guard:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            index.rename(marker)


def _remove_obsolete(root: Path) -> None:
    """Remove only catalogued files from an app-created pack. Never follow user links."""
    if root.is_symlink() or root.is_junction() or not root.is_dir():
        return
    index = root / "index.json"
    marker = root / ".retired-index.json"
    catalog = marker if marker.exists() else index
    if catalog.is_symlink() or not catalog.is_file() or catalog.stat().st_size > 8 * 1024**2:
        return
    files = _catalog(catalog.read_bytes())
    expected = {_asset_path(root, name) for name in files}
    # Leave unexpected files, links and their enclosing packs completely alone.
    allowed_dirs = {parent for item in expected for parent in item.relative_to(root).parents}
    paths = []
    directories = []
    for base, dirs, names in root.walk(on_error=_raise_walk_error):
        for name in dirs:
            child = base / name
            if child.relative_to(root) not in allowed_dirs or child.is_symlink() or child.is_junction():
                return
            directories.append(child)
        for name in names:
            child = base / name
            if child == catalog:
                continue
            if child not in expected or child.is_symlink() or not child.is_file():
                return
            paths.append(child)
    if catalog == index:
        _retire(index, marker)
    # Leave the marker in place on a sharing violation so the next startup can retry.
    for path in paths:
        path.unlink()
    for directory in reversed(directories):
        directory.rmdir()
    marker.unlink()
    root.rmdir()


def _raise_walk_error(error):
    raise error


def cleanup_obsolete(store: Path | None = None) -> None:
    """Best effort only. A shared fallback store may have a separate active version."""
    stores = [store] if store is not None else {get_bundle_data_dir() / "mapfx", get_data_dir() / "mapfx"}
    for parent in stores:
        try:
            pointer = parent / "active.json"
            if parent.is_symlink() or parent.is_junction() or pointer.is_symlink() or not pointer.is_file():
                continue
            with _lock:
                # New pack names are unique. Ignore a writer between staging rename and publication.
                candidates = [p for p in parent.iterdir() if _PACK.fullmatch(p.name)
                              and not p.with_suffix(".json").exists()]
                if len(candidates) < 2:
                    continue
                active, _ = _read_install(pointer, force=True)
                for path in candidates:
                    if path != active:
                        try:
                            _remove_obsolete(path)
                        except (OSError, ValueError, TypeError, KeyError, RecursionError, MapFxError) as exc:
                            logger.info("Deferred obsolete MapFX cleanup for %s: %s", path.name, exc)
        except (OSError, ValueError, TypeError, KeyError, RecursionError, MapFxError) as exc:
            logger.info("Skipping MapFX cleanup without verified active pack: %s", exc)


def install(directory: Path, version: str, progress, *, store: Path | None = None) -> None:
    """Publish one pointer only after all files pass. Active sessions keep their old paths."""
    global _steam_session
    parent = store if store is not None else storage()
    parent.mkdir(parents=True, exist_ok=True)
    name = "pack-" + uuid.uuid4().hex
    stage = parent / ("staging-" + name)
    stage.mkdir()
    pending = parent / (name + ".json")
    try:
        progress("extracting", 0)
        checksum = _unpack(directory, stage, version, progress)
        _verify(stage, checksum)
        pending.write_text(json.dumps({"directory": name, "manifest": version, "index_sha256": checksum}),
                           encoding="utf-8")
        with _lock:
            stage = stage.rename(parent / name)
            pending.replace(parent / "active.json")
            # Readers keep their own reference until the current operation finishes.
            _steam_session = None
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        pending.unlink(missing_ok=True)
        raise
    cleanup_obsolete(parent)


def resource_root(cs2_path: str) -> Path:
    """A subscribed retail copy is read-only. Never extract into the game directory."""
    global _steam_session
    session = getattr(_readers, "current", None)
    if session is not None and "root" in session:
        return session["root"]
    with _lock:
        active = installed()
        if active:
            root = active[0]
            if session is not None:
                try:
                    session["index"] = _pin(root)
                except OSError as exc:
                    raise MapFxError("地图特效资源正在更新，请重试。") from exc
        else:
            _, copy = fx.inspect_workshop(cs2_path)
            if copy is None:
                raise MapFxError("请先在地图材质设置中下载或修复 MapFX 工坊资源包。")
            if _steam_session is None or _steam_session[0] != copy:
                temp = tempfile.TemporaryDirectory(dir=storage(), prefix="subscribed-", ignore_cleanup_errors=True)
                try:
                    fx.read_pack(copy.index, Path(temp.name))
                    if fx.inspect_workshop(cs2_path)[1] != copy:
                        raise MapFxError("Workshop changed during extraction")
                except Exception as exc:
                    temp.cleanup()
                    raise MapFxError("MapFX 工坊资源包解压失败，请重新下载。") from exc
                _steam_session = copy, temp
            if session is not None:
                session["subscription"] = _steam_session
            root = Path(_steam_session[1].name)
        if session is not None:
            session["root"] = root
        return root
