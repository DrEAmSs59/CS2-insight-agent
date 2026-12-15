"""On-demand anonymous SteamCMD download, isolated from the user's Steam library."""
from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path

import httpx

from . import mapfx_assets as assets
from . import mapfx_workshop as workshop
from .mapfx_manifest import verify_download
from .tls import public_ssl_context

logger = logging.getLogger(__name__)
_BOOTSTRAP = "https://steamcdn-a.akamaihd.net/client/installer/steamcmd.zip"
_BOOTSTRAP_SHA256 = "fc103a323d70caaac475ae1cfcacfd8eec4c6b1e130005c4793f2013b4b019f8"
_DETAILS = "https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/"
_guard = threading.Lock()
_check_lock = threading.Lock()
_next_check = 0.0
_version = None
_job = {}


def remote_version(force=False):
    global _next_check, _version
    with _check_lock:
        if not force and time.monotonic() < _next_check:
            return _version
        try:
            result = httpx.post(_DETAILS, verify=public_ssl_context(), timeout=5,
                                data={"itemcount": "1", "publishedfileids[0]": workshop.ITEM_ID})
            result.raise_for_status()
            item = result.json()["response"]["publishedfiledetails"][0]
            version = str(item["hcontent_file"])
            if (item["result"] != 1 or str(item["consumer_app_id"]) != "730"
                    or str(item["publishedfileid"]) != workshop.ITEM_ID
                    or not re.fullmatch(r"[1-9]\d{0,19}", version)):
                raise ValueError("Unexpected Workshop metadata")
            _version = version
        except (httpx.HTTPError, OSError, ValueError, IndexError, TypeError, KeyError) as exc:
            logger.info("MapFX version check unavailable: %s", exc)
            _version = None
        _next_check = time.monotonic() + (300 if _version else 60)
        return _version


def _steamcmd_path(path: Path) -> Path:
    """SteamCMD's self-update can fail to relaunch from a verbatim Windows path."""
    raw = str(path)
    if os.name != "nt" or not raw.startswith("\\\\?\\"):
        return path
    if raw[:8].upper() == "\\\\?\\UNC\\":
        normal = Path("\\\\" + raw[8:])
    elif re.match(r"[A-Za-z]:\\", raw[4:]):
        normal = Path(raw[4:])
    else:
        return path
    # A verbatim name with trailing dots/spaces can resolve to a different folder.
    if not normal.samefile(path):
        raise OSError("SteamCMD path resolves to a different directory")
    return normal


@contextmanager
def _ascii_path(client: Path):
    client = _steamcmd_path(client)
    if str(client).isascii():
        yield client
        return
    import _winapi
    # Use a private, randomly named directory. Never reuse or take ownership of a junction.
    for parent in dict.fromkeys([*client.parents, Path(sys.executable).parent, Path(tempfile.gettempdir())]):
        if not str(parent).isascii():
            continue
        try:
            base = Path(tempfile.mkdtemp(prefix="mapfx-", dir=_steamcmd_path(parent)))
        except OSError:
            continue
        link = base / "client"
        try:
            try:
                _winapi.CreateJunction(str(client), str(link))
            except OSError:
                continue
            if not link.is_junction() or not link.samefile(client):
                raise OSError("Unexpected MapFX client junction")
            yield link
            return
        finally:
            if link.is_junction():
                link.rmdir()
            base.rmdir()
    raise OSError("SteamCMD needs a writable ASCII path")


def _fetch_bootstrap() -> bytes:
    buffer = io.BytesIO()
    with httpx.stream("GET", _BOOTSTRAP, verify=public_ssl_context(), timeout=20) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes():
            buffer.write(chunk)
            if buffer.tell() > 8 * 1024**2:
                raise ValueError("Unexpected SteamCMD archive size")
    with zipfile.ZipFile(buffer) as archive:
        info = archive.getinfo("steamcmd.exe")
        if info.file_size > 16 * 1024**2:
            raise ValueError("Unexpected SteamCMD executable size")
        exe = archive.read(info)
    if hashlib.sha256(exe).hexdigest() != _BOOTSTRAP_SHA256:
        raise ValueError("Unrecognized SteamCMD bootstrapper")
    return exe


def _bootstrap(client: Path) -> None:
    cache = client.parent / "bootstrap.bin"
    exe = cache.read_bytes() if cache.is_file() and cache.stat().st_size < 16 * 1024**2 else b""
    if hashlib.sha256(exe).hexdigest() != _BOOTSTRAP_SHA256:
        for attempt in range(3):
            try:
                exe = _fetch_bootstrap()
                break
            except (httpx.HTTPError, zipfile.BadZipFile):
                if attempt == 2:
                    raise
                time.sleep(1 + attempt)
        with tempfile.NamedTemporaryFile(dir=cache.parent, delete=False) as f:
            f.write(exe)
        Path(f.name).replace(cache)
    with (client / "steamcmd.exe").open("xb") as out:
        out.write(exe)


def _tail(path: Path) -> bytes:
    try:
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 32768))
            return stream.read()
    except OSError:
        return b""


def _download(client: Path, progress) -> None:
    command = [str(client / "steamcmd.exe"), "+@ShutdownOnFailedCommand", "1",
               "+@NoPromptForPassword", "1", "+login", "anonymous",
               "+workshop_download_item", "730", workshop.ITEM_ID, "+quit"]
    progress("connecting")
    started = time.monotonic()
    with (client / "steamcmd-output.log").open("wb") as log:
        with subprocess.Popen(command, shell=False, stdin=subprocess.DEVNULL, stdout=log,
                              stderr=subprocess.STDOUT, cwd=client,
                              creationflags=subprocess.CREATE_NO_WINDOW) as proc:
            while proc.poll() is None:
                if time.monotonic() - started > 1800:
                    proc.kill()
                    raise TimeoutError("SteamCMD timeout")
                if b"Downloading item " in _tail(client / "logs/console_log.txt"):
                    progress("downloading")
                time.sleep(0.5)
    # A self-updating bootstrapper can return 7 even after a successful download.
    if f"Download item {workshop.ITEM_ID} result : OK".encode() not in _tail(client / "logs/workshop_log.txt"):
        if _tail(client / "logs/workshop_log.txt"):
            phase = "workshop"
        elif _tail(client / "logs/console_log.txt"):
            phase = "login"
        elif b"Update complete, launching" in _tail(client / "logs/bootstrap_log.txt"):
            phase = "self-update restart"
        else:
            phase = "bootstrap"
        raise RuntimeError(f"SteamCMD download failed (exit {proc.returncode}, stage {phase})")


def run_install(progress):
    progress("preparing")
    store = assets.storage()
    if shutil.disk_usage(store).free < 1150 * 1024**2:
        raise OSError(28, "Not enough space for MapFX")
    expected = remote_version(force=True)
    with tempfile.TemporaryDirectory(dir=store, prefix="steam-", ignore_cleanup_errors=True) as temp:
        client = Path(temp)
        _bootstrap(client)
        with _ascii_path(client) as alias:
            _download(alias, progress)
        progress("verifying", 0)
        directory, version = verify_download(client, expected, progress)
        assets.install(directory, version, progress, store=store)
        logger.info("MapFX Workshop item %s installed, manifest %s", workshop.ITEM_ID, version)


def _progress(phase, percent=None):
    with _guard:
        _job.update(status=phase, percent=percent)


def _worker():
    reason = None
    try:
        run_install(_progress)
    except Exception as exc:
        logger.exception("MapFX installation failed")
        phase = _job.get("status")
        reason = ("space" if getattr(exc, "errno", None) == 28 else
                  "integrity" if phase in {"verifying", "extracting"} else
                  "bootstrap" if phase == "preparing" else "network")
    finally:
        with _guard:
            _job.clear()
            if reason:
                _job.update(status="failed", reason=reason)


def start():
    with _guard:
        if not _job or _job.get("status") == "failed":
            _job.clear()
            _job.update(status="preparing")
            threading.Thread(target=_worker, daemon=True, name="mapfx-install").start()
        return dict(_job)


def status(cs2_path: str, *, check_updates=False):
    with _guard:
        job = dict(_job)
    if job and job["status"] != "failed":
        return job
    try:
        active = assets.installed()
        local = "ready" if active else workshop.mapfx_status(cs2_path)
    except assets.MapFxError:
        active, local = None, "unrecognized"
    if job:
        return {**job, "previous_ready": local == "ready"}
    if local != "ready" or not check_updates:
        return {"status": local}
    version = active[1] if active else assets.BASE_VERSION
    latest = remote_version()
    return {"status": "update" if latest and latest != version else "ready",
            "source": "cache" if active else "steam", "manifest": version,
            "offline": latest is None}
