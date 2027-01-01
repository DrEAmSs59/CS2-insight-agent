"""On-demand Workshop download through Steam with an isolated SteamCMD fallback."""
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
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path

import httpx

from . import mapfx_assets as assets
from . import mapfx_workshop as workshop
from .mapfx_manifest import _file_list, verify_download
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
            result = httpx.post(_DETAILS, verify=public_ssl_context(), timeout=5, trust_env=False,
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


# Keep only a verified bootstrapper between runs. Valve still checks, updates
# and installs the actual client. This pin is independent of Workshop versions.
_UPDATE_CN = "https://client-update.queniuqe.com"
_UPDATE_GLOBAL = "https://client-update.steamstatic.com"
# Fixed mainland SteamPipe CDN candidates. Never accept a host from an API caller.
# The client updater, anonymous login and the user's own Steam are independent.
_CN_CONTENT_SERVERS = (
    "st.dl.eccdnx.com", "st.dl.bscstorage.net", "dl.steam.clngaa.com",
    "xz.pphimalayanrt.com", "st.dl.pinyuncloud.com", "lv.queniujq.cn",
)
_BOOT64_ARCHIVE = "steamcmd_win64.zip.fb13b7b8283adaea23c64d6449b76d1091edf8e0"
_BOOT64_ZIP_SHA256 = "a2f8d851a0279998c56197bf6446cd10cda0adc81bc481a155754e5d1745df7b"
_BOOT64_SHA256 = "feff6b0ffe0193236121938bd8377884ac4b19a865eeb232a705817335740d44"


def _probe_mirror(host: str) -> str | None:
    try:
        with httpx.stream("GET", host + "/steam_cmd_win64", verify=public_ssl_context(),
                          trust_env=False, timeout=3) as response:
            response.raise_for_status()
            head = next(response.iter_bytes(chunk_size=128), b"")
            if head.lstrip().startswith(b'"win64"') and b'"version"' in head:
                return host
    except (httpx.HTTPError, OSError):
        pass
    return None


def _select_mirror() -> str | None:
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        return None
    # Probe only two fixed Steam client update hosts, never a Workshop URL.
    # Do not let a slow route hold the winner or infer location from the UI language.
    pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="mapfx-mirror")
    try:
        probes = [pool.submit(_probe_mirror, host) for host in (_UPDATE_CN, _UPDATE_GLOBAL)]
        for probe in as_completed(probes, timeout=4):
            if host := probe.result():
                return host
    except TimeoutError:
        pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return _UPDATE_GLOBAL


def _probe_content(server: str) -> float | None:
    """Rank by time to HTTPS headers. A depot request still needs Steam authorization."""
    try:
        start = time.monotonic()
        with httpx.stream("HEAD", f"https://{server}/", follow_redirects=False, trust_env=False,
                          verify=public_ssl_context(), timeout=2.5) as response:
            if 200 <= response.status_code < 400 or response.status_code in (403, 404, 405):
                return time.monotonic() - start
    except (httpx.HTTPError, OSError):
        pass
    return None


def _content_routes(locale: str) -> list[str | None]:
    if locale != "zh":
        return [None, None]  # Steam selects the CDN on both attempts.
    pool = ThreadPoolExecutor(max_workers=len(_CN_CONTENT_SERVERS), thread_name_prefix="mapfx-cdn")
    ranked = []
    try:
        probes = {pool.submit(_probe_content, server): server for server in _CN_CONTENT_SERVERS}
        for probe in as_completed(probes, timeout=3.5):
            latency = probe.result()
            if latency is not None:
                ranked.append((latency, probes[probe]))
    except TimeoutError:
        pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    # This legacy host can answer HEAD quickly but still lack the Workshop depot.
    # Only consider it after the other reachable mainland endpoints.
    ranked.sort(key=lambda pair: (pair[1] == "st.dl.bscstorage.net", pair[0]))
    servers = [server for _, server in ranked]
    if not servers:
        raise _SteamFailure("steam_routes", "no mainland HTTPS content server available")
    return servers if len(servers) > 1 else servers * 2


def _read_archive(url: str, exe_digest: str, archive_digest: str | None = None) -> bytes:
    buffer = io.BytesIO()
    with httpx.stream("GET", url, verify=public_ssl_context(), timeout=8, trust_env=False) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes():
            buffer.write(chunk)
            if buffer.tell() > 8 * 1024**2:
                raise ValueError("Unexpected SteamCMD archive size")
    if archive_digest and hashlib.sha256(buffer.getbuffer()).hexdigest() != archive_digest:
        raise ValueError("Unexpected SteamCMD archive digest")
    with zipfile.ZipFile(buffer) as archive:
        info = archive.getinfo("steamcmd.exe")
        if info.file_size > 16 * 1024**2:
            raise ValueError("Unexpected SteamCMD executable size")
        exe = archive.read(info)
    if hashlib.sha256(exe).hexdigest() != exe_digest:
        raise ValueError("Unrecognized SteamCMD bootstrapper")
    return exe


def _fetch_bootstrap() -> bytes:
    return _read_archive(_BOOTSTRAP, _BOOTSTRAP_SHA256)


def _load_bootstrap(cache: Path, digest: str, fetch) -> bytes:
    if cache.is_file() and cache.stat().st_size < 16 * 1024**2:
        data = cache.read_bytes()
        if hashlib.sha256(data).hexdigest() == digest:
            return data
    data = fetch()
    f = tempfile.NamedTemporaryFile(dir=cache.parent, delete=False)
    temp = Path(f.name)
    try:
        with f:
            f.write(data)
        temp.replace(cache)
    finally:
        temp.unlink(missing_ok=True)
    return data


def _bootstrap(client: Path, host: str | None = None) -> str | None:
    # Running Valve's legacy installer on x64 downloads both win32 and win64.
    # Prefer the signed x64 package. A removed/stale ZIP falls back to Valve's
    # standard installer and never changes either pinned digest.
    if host:
        for candidate in dict.fromkeys((host, _UPDATE_GLOBAL)):
            try:
                exe = _load_bootstrap(
                    client.parent / "bootstrap64.bin", _BOOT64_SHA256,
                    lambda: _read_archive(f"{candidate}/{_BOOT64_ARCHIVE}", _BOOT64_SHA256, _BOOT64_ZIP_SHA256),
                )
            except (httpx.HTTPError, zipfile.BadZipFile, KeyError, ValueError):
                logger.info("SteamCMD x64 bootstrap unavailable on %s", candidate)
                continue
            with (client / "steamcmd.exe").open("xb") as out:
                out.write(exe)
            return candidate
    for attempt in range(3):
        try:
            exe = _load_bootstrap(client.parent / "bootstrap.bin", _BOOTSTRAP_SHA256, _fetch_bootstrap)
            break
        except (httpx.HTTPError, zipfile.BadZipFile):
            if attempt == 2:
                raise
            time.sleep(1 + attempt)
    with (client / "steamcmd.exe").open("xb") as out:
        out.write(exe)
    return None


def _tail(path: Path) -> bytes:
    try:
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 32768))
            return stream.read()
    except OSError:
        return b""



class _SteamFailure(RuntimeError):
    def __init__(self, stage, message):
        self.stage = stage
        super().__init__(f"SteamCMD download failed ({message}, stage {stage})")


def _state(client: Path) -> tuple[str, int | None]:
    console = _tail(client / "logs/console_log.txt")
    if (b"Downloading item " in console
            or b"Starting Workshop download job" in _tail(client / "logs/workshop_log.txt")):
        return "downloading", None
    if b"Waiting for user info" in console:
        return "steam_user", None
    if b"Waiting for client config" in console:
        return "steam_config", None
    if console:
        return "connecting", None
    # A fresh client can update and restart more than once. Never treat the
    # updater percentage as the Workshop file's download percentage.
    tail = _tail(client / "steamcmd-output.log")
    matches = re.findall(rb"\[\s*(\d{1,3})%\]", tail)
    return "steam_update", min(100, int(matches[-1])) if matches else None


@contextmanager
def _own_tree(proc):
    """Close only this SteamCMD process tree on backend exit or timeout."""
    if os.name != "nt":
        yield
        return
    import ctypes
    from ctypes import wintypes as w

    class BasicLimits(ctypes.Structure):
        _fields_ = [("times", ctypes.c_int64 * 2), ("flags", w.DWORD),
                    ("min_ws", ctypes.c_size_t), ("max_ws", ctypes.c_size_t),
                    ("active", w.DWORD), ("affinity", ctypes.c_size_t),
                    ("priority", w.DWORD), ("scheduling", w.DWORD)]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("basic", BasicLimits), ("io", ctypes.c_uint64 * 6),
                    ("memory", ctypes.c_size_t * 4)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    kernel.CreateJobObjectW.restype = w.HANDLE
    kernel.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    job = kernel.CreateJobObjectW(None, None)
    try:
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if (not job or not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
                or not kernel.AssignProcessToJobObject(job, int(proc._handle))):
            error = ctypes.get_last_error()
            proc.kill()
            raise ctypes.WinError(error)
        yield
    finally:
        if job:
            kernel.CloseHandle(job)


def _check_content_host(client: Path, server: str) -> bool:
    # SteamCMD can change independently of the app. Stop if it ignored the override.
    data = _tail(client / "logs/content_log.txt")
    hosts = re.findall(rb"Created download interface [^\r\n]*? to host (\S+)", data)
    if any(host.lower() != server.encode("ascii") for host in hosts):
        raise _SteamFailure("downloading", "unexpected content server")
    return bool(hosts)


def _download(client: Path, progress, host: str | None = None, *,
              content_server: str | None = None, deadline: float | None = None) -> None:
    command = [str(client / "steamcmd.exe")]
    if host == _UPDATE_CN:
        # Package source and Workshop source are independent. Neither selects the login server.
        command.extend(["-overridepackageurl", _UPDATE_CN])
    command.extend(["+@ShutdownOnFailedCommand", "1", "+@NoPromptForPassword", "1"])
    if content_server is not None:
        if content_server not in _CN_CONTENT_SERVERS:
            raise ValueError("Unknown Workshop content server")
        command.extend(["+@ForceContentServer", content_server, "+@ForceContentServerType", "CDN",
                        "+@ForceContentServerHTTPS", "1"])
    logger.info("MapFX requesting Workshop route: %s", content_server or "automatic")
    command.extend(["+login", "anonymous", "+workshop_download_item", "730", workshop.ITEM_ID, "+quit"])
    started = time.monotonic()
    if deadline is None:
        deadline = started + 1800
    confirmed = False
    phase, changed = "steam_update", started
    progress(phase)
    with (client / "steamcmd-output.log").open("wb") as log:
        with subprocess.Popen(command, shell=False, stdin=subprocess.DEVNULL, stdout=log,
                              stderr=subprocess.STDOUT, cwd=client,
                              creationflags=subprocess.CREATE_NO_WINDOW) as proc, _own_tree(proc):
            previous = None
            while proc.poll() is None:
                stage, percent = _state(client)
                if content_server and stage == "downloading":
                    try:
                        confirmed = _check_content_host(client, content_server) or confirmed
                    except _SteamFailure:
                        proc.kill()
                        raise
                now = time.monotonic()
                if (stage, percent) != previous:
                    if stage != phase:
                        logger.info("MapFX %s -> %s after %.1fs", phase, stage, now - changed)
                    phase, changed, previous = stage, now, (stage, percent)
                    progress(stage, percent)
                # Steam can retry an individual connection after about 75 s.
                limit = 180 if stage == "connecting" else 120
                if now >= deadline or (stage != "downloading" and now - changed > limit):
                    proc.kill()
                    raise _SteamFailure(stage, "timeout")
                time.sleep(0.5)
    # The bootstrapper can return 7 after a successful download. Require a
    # current attempt's completion record, then verify the actual content.
    workshop_log = _tail(client / "logs/workshop_log.txt")
    if f"Download item {workshop.ITEM_ID} result : OK".encode() not in workshop_log:
        stage, _ = _state(client)
        if stage == "steam_update" and b"Update complete, launching" in _tail(client / "logs/bootstrap_log.txt"):
            stage = "self-update restart"
        raise _SteamFailure(stage, f"exit {proc.returncode}")
    if content_server and not (_check_content_host(client, content_server) or confirmed):
        raise _SteamFailure("downloading", "could not confirm mainland content server")


def _run_client(client, progress, host, locale="en"):
    if locale == "zh":
        progress("steam_routes")
    routes = _content_routes(locale)
    deadline = time.monotonic() + 1800
    with _ascii_path(client) as alias:
        for attempt, server in enumerate(routes):
            if attempt:
                # Only stage files are reusable. Completion records belong to one attempt.
                for name in ("console_log.txt", "workshop_log.txt", "bootstrap_log.txt", "content_log.txt"):
                    (client / "logs" / name).unlink(missing_ok=True)
                progress("retrying")
                time.sleep(2)
            if time.monotonic() >= deadline:
                raise _SteamFailure("downloading", "timeout")
            try:
                _download(alias, progress, host, content_server=server, deadline=deadline)
                return
            except _SteamFailure as exc:
                if attempt + 1 >= len(routes) or time.monotonic() >= deadline:
                    raise
                # An alternative content server cannot fix an anonymous login outage.
                if attempt and exc.stage != "downloading":
                    raise
                logger.warning("MapFX retrying Workshop download: %s", exc)
                if exc.stage in {"steam_update", "self-update restart"}:
                    host = None


def _partial_files(root: Path, version: str) -> list[Path]:
    """Only data from our one item may cross launches, never client binaries or config."""
    base = Path("steamapps/workshop")
    downloads = base / "downloads"
    manifest = Path("depotcache") / f"730_{version}.manifest"
    patch = downloads / f"state_730_730_{workshop.ITEM_ID}.patch"
    acf = base / "appworkshop_730.acf"
    if root.is_symlink() or root.is_junction():
        return []

    def regular(path, limit):
        full = root / path
        return (full.is_file() and full.resolve() == root.resolve() / path
                and 0 < full.stat().st_size <= limit)

    if not all(regular(name, 8 * 1024**2) for name in (patch, manifest, acf)):
        return []
    files = _file_list((root / manifest).read_bytes(), version)
    if len(files) > 64 or sum(size for size, _ in files.values()) > 1024**3:
        return []
    folder = downloads / "730" / workshop.ITEM_ID
    volume = [folder / k for k, (size, _) in files.items()
              if k.endswith(".vpk") and regular(folder / k, size)]
    return [manifest, acf, *volume, patch] if volume else []


def _resume(client: Path, expected: str | None):
    if not expected:
        return
    store = client.parent
    # A hard exit can leave a steam-* directory. Copy only known passive
    # files to a clean folder; never launch an executable from an old run.
    candidates = [store / "partial", *store.glob("steam-????????")]
    for previous in candidates:
        if previous == client:
            continue
        try:
            files = _partial_files(previous, expected)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if not files:
            continue
        try:
            for name in files:
                target = client / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(previous / name, target)
        except OSError as exc:
            # An old download may disappear or still be locked. Never leave a
            # half-copied patch in this otherwise fresh client.
            for name in files:
                (client / name).unlink(missing_ok=True)
            if exc.errno == 28:
                raise
            logger.info("MapFX could not reuse old staging files; downloading fresh")
            continue
        logger.info("MapFX offered an incomplete %s download to Steam for verification", expected)
        return


def _save_partial(client: Path, expected: str | None):
    if not expected:
        return
    try:
        files = _partial_files(client, expected)
        if not files:
            return
        cache = client.parent / "partial"
        # The patch is last. A torn save without its state must be ignored.
        for name in files:
            parent = client.parent
            for part in ("partial", *name.parent.parts):
                parent = parent / part
                parent.mkdir(exist_ok=True)
                if parent.is_symlink() or parent.is_junction():
                    raise ValueError("Unexpected MapFX cache path")
        (cache / files[-1]).unlink(missing_ok=True)
        for name in files:
            (client / name).replace(cache / name)
    except (OSError, ValueError, KeyError, TypeError):
        logger.warning("Could not retain MapFX partial download", exc_info=True)


def _clear_partial(store: Path, version: str):
    cache = store / "partial"
    try:
        for name in _partial_files(cache, version):
            (cache / name).unlink(missing_ok=True)
    except (OSError, ValueError, KeyError, TypeError):
        logger.info("Could not remove MapFX partial download")


def _desktop_client(cs2_path: str) -> tuple[Path, Path] | None:
    """Only hand off to the installed Steam instance running for this Windows user."""
    if os.name != "nt" or not cs2_path:
        return None
    import ctypes
    import winreg
    from ctypes import wintypes as w
    from .env_utils import _steam_install_from_registry

    folder = workshop._workshop_folder(cs2_path)
    root = _steam_install_from_registry()
    if not folder or not root or not root.is_absolute():
        return None
    library = folder.parents[4]
    if not (library / "steamapps/appmanifest_730.acf").is_file():
        return None
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam\ActiveProcess") as key:
        pid = winreg.QueryValueEx(key, "pid")[0]
        if not pid or not winreg.QueryValueEx(key, "ActiveUser")[0]:
            return None

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.OpenProcess.restype = w.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        image = ctypes.create_unicode_buffer(32768)
        size = w.DWORD(len(image))
        if not kernel.QueryFullProcessImageNameW(handle, 0, image, ctypes.byref(size)):
            return None
        exe = root / "steam.exe"
        if Path(image.value).name.lower() != "steam.exe" or not exe.samefile(image.value):
            return None
        return exe, library
    finally:
        kernel.CloseHandle(handle)


def _log_position(path: Path) -> tuple[int, int]:
    try:
        stat = path.stat()
        return stat.st_ino, stat.st_size
    except OSError:
        return 0, 0


def _desktop_request(exe: Path, progress) -> bool:
    """Watch only this item's new records. Steam owns the download, even on app exit."""
    log = exe.parent / "logs/workshop_log.txt"
    inode, offset = _log_position(log)
    progress("steam_client")
    # All arguments are fixed. No credentials, Steam URLs, console input or subscription.
    launcher = subprocess.Popen(
        [str(exe), "-silent", "+workshop_download_item", "730", workshop.ITEM_ID],
        cwd=exe.parent, shell=False, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    target = f"[AppID 730] Download item {workshop.ITEM_ID} ".encode()
    started = time.monotonic()
    accepted = False
    pending = b""
    while True:
        current, end = _log_position(log)
        if current and (current != inode or end < offset):
            inode, offset, pending = current, 0, b""
        if end > offset:
            try:
                with log.open("rb") as stream:
                    stream.seek(max(offset, end - 65536))
                    data = stream.read(65536)
                    offset = stream.tell()
            except OSError:
                data = b""
            *lines, pending = (pending + data).split(b"\n")
            pending = pending[-1024:]
            for line in lines:
                _, found, message = line.partition(target)
                if not found:
                    continue
                if message.startswith(b"requested by app") and not accepted:
                    accepted = True
                    progress("steam_client_download")
                    logger.info("Steam client accepted MapFX download")
                if accepted and message.startswith(b"result : "):
                    logger.info("Steam client finished MapFX request after %.1fs", time.monotonic() - started)
                    return message.strip() == b"result : OK"
        elapsed = time.monotonic() - started
        if not accepted and (elapsed > 12 or launcher.poll() not in (None, 0)):
            return False
        if elapsed > 1800:
            # Never start a second transfer while the client may still be in its queue.
            raise _SteamFailure("steam_client_download", "client queue timeout")
        time.sleep(0.5)


def _desktop_download(cs2_path: str, progress) -> tuple[Path, str] | None:
    try:
        client = _desktop_client(cs2_path)
        if not client:
            return None
        exe, library = client
        if not _desktop_request(exe, progress):
            logger.info("Steam client did not complete the request, falling back to SteamCMD")
            return None
        progress("verifying", 0)
        return verify_download(library, remote_version(force=True), progress, steam_root=exe.parent)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.info("Cannot use desktop Workshop copy, falling back to SteamCMD: %s", exc)
        return None


def run_install(progress, cs2_path: str = "", locale: str = "en"):
    progress("preparing")
    store = assets.storage()
    if shutil.disk_usage(store).free < 1150 * 1024**2:
        raise OSError(28, "Not enough space for MapFX")
    desktop = _desktop_download(cs2_path, progress)
    if desktop:
        directory, version = desktop
        assets.install(directory, version, progress, store=store)
        _clear_partial(store, version)
        logger.info("MapFX installed from Steam client, manifest %s", version)
        return
    progress("preparing")
    # SteamCMD stores the Workshop volumes alongside the expanded pack.
    if shutil.disk_usage(store).free < 2 * 1024**3:
        raise OSError(28, "Not enough space for MapFX download and extraction")
    expected = remote_version(force=True)
    with tempfile.TemporaryDirectory(dir=store, prefix="steam-", ignore_cleanup_errors=True) as temp:
        client = Path(temp)
        host = _bootstrap(client, _select_mirror())
        logger.info("MapFX SteamCMD update route: %s", host or "standard")
        _resume(client, expected)
        try:
            _run_client(client, progress, host, locale)
        except _SteamFailure:
            _save_partial(client, expected)
            raise
        progress("verifying", 0)
        directory, version = verify_download(client, expected, progress)
        assets.install(directory, version, progress, store=store)
        _clear_partial(store, version)
        logger.info("MapFX Workshop item %s installed, manifest %s", workshop.ITEM_ID, version)


def _progress(phase, percent=None):
    with _guard:
        if phase != _job.get("status"):
            _job["_since"] = time.monotonic()
        if phase == "retrying":
            _job["attempt"] = _job.get("attempt", 1) + 1
        _job.update(status=phase, percent=percent)


def _worker(cs2_path: str = "", locale: str = "en"):
    reason = None
    try:
        run_install(_progress, cs2_path, locale)
    except Exception as exc:
        logger.exception("MapFX installation failed")
        phase = _job.get("status")
        reason = ("space" if getattr(exc, "errno", None) == 28 else
                  "integrity" if phase in {"verifying", "extracting"} else
                  "bootstrap" if phase == "preparing" else
                  "signin" if phase in {"connecting", "steam_config", "steam_user"} else
                  "client_queue" if phase == "steam_client_download" else
                  "mainland" if phase == "steam_routes" or (locale == "zh" and phase == "downloading") else
                  "updater" if phase == "steam_update" else "network")
    finally:
        with _guard:
            _job.clear()
            if reason:
                _job.update(status="failed", reason=reason)


def _snapshot():
    job = dict(_job)
    since = job.pop("_since", None)
    if since is not None and job.get("status") in {
        "steam_client", "steam_client_download", "steam_routes", "steam_update", "connecting", "steam_config", "steam_user", "downloading",
    }:
        job["elapsed"] = int(time.monotonic() - since)
    return job


def start(cs2_path: str = "", locale: str = "en"):
    with _guard:
        if not _job or _job.get("status") == "failed":
            _job.clear()
            _job.update(status="preparing")
            threading.Thread(target=_worker, args=(cs2_path, locale), daemon=True, name="mapfx-install").start()
        return _snapshot()


def status(cs2_path: str, *, check_updates=False):
    with _guard:
        job = _snapshot()
    if job and job["status"] != "failed":
        return job
    try:
        active = assets.installed()
        local, subscription = ("ready", None) if active else workshop.inspect_workshop(cs2_path)
    except assets.MapFxError:
        active, local = None, "unrecognized"
    # A newly completed real Steam subscription can recover a failed
    # anonymous download without restarting Insight.
    if job and not (local == "ready" and active is None):
        return {**job, "previous_ready": local == "ready"}
    if local != "ready" or not check_updates:
        return {"status": local}
    version = active[1] if active else subscription.version
    latest = remote_version()
    return {**scene_capabilities(active, subscription),
            "status": "update" if latest and latest != version else "ready",
            "source": "cache" if active else "steam", "manifest": version,
            "offline": latest is None}


def scene_capabilities(active, subscription):
    """Only inspect the selected local copy; queue checks never contact Steam."""
    layered = (all((active[0] / key).is_file() for key in workshop.scene_members())
               if active else workshop.supports_scene_layers(subscription))
    capabilities = {}
    if layered:
        capabilities["dynamic_shadows_supported"] = (
            workshop.has_shadow_assets(active[0]) if active else workshop.supports_dynamic_shadows(subscription)
        )
        capabilities["soaked_supported"] = (
            workshop.has_soaked_assets(active[0]) if active else workshop.supports_soaked(subscription)
        )
        capabilities["sand_supported"] = (
            workshop.has_sand_assets(active[0]) if active else workshop.supports_sand(subscription)
        )
    return {"scene_layers": layered, **capabilities}
