"""MapFX download state, staged installation and offline behavior."""
import hashlib
import json
import os
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import mapfx_assets as assets, mapfx_download as dl, mapfx_manifest as manifest


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setenv("CS2_INSIGHT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("CS2_INSIGHT_BUNDLE_DATA_DIR", raising=False)
    monkeypatch.setattr(dl, "_job", {})
    monkeypatch.setattr(assets, "_checked", None)


def fake_extract(directory, stage, version, progress):
    files = {}
    for folder in assets.ROOTS:
        key = folder + "/example.vpk"
        (stage / folder).mkdir()
        (stage / key).write_bytes(b"data")
        files[key] = {"bytes": 4, "sha256": hashlib.sha256(b"data").hexdigest()}
    raw = json.dumps({"app_id": 730, "resource_root": "mapfx", "schema_version": 1, "files": files}).encode()
    (stage / "index.json").write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize("denied", [False, True])
def test_desktop_download_uses_one_writable_store(tmp_path, monkeypatch, denied):
    bundle = tmp_path / "安装路径" / "data"
    monkeypatch.setenv("CS2_INSIGHT_BUNDLE_DATA_DIR", str(bundle))
    preferred = bundle / "mapfx"
    fallback = tmp_path / "mapfx"
    assert assets.installed() is None
    assert not preferred.exists() and not fallback.exists()
    if denied:
        preferred.mkdir(parents=True)
        mkdir = Path.mkdir

        def deny_probe(path, *args, **kwargs):
            if path.parent == preferred:
                raise PermissionError("read only")
            return mkdir(path, *args, **kwargs)

        monkeypatch.setattr(Path, "mkdir", deny_probe)
    store = fallback if denied else preferred

    def disk_usage(path):
        assert path == store
        return SimpleNamespace(free=2 * 1024**3)

    monkeypatch.setattr(dl.shutil, "disk_usage", disk_usage)
    monkeypatch.setattr(dl, "remote_version", lambda **kw: "111")
    monkeypatch.setattr(dl, "_select_mirror", lambda: None)
    monkeypatch.setattr(dl, "_fetch_bootstrap", lambda: b"test bootstrap")
    monkeypatch.setattr(dl, "_ascii_path", nullcontext)
    monkeypatch.setattr(dl, "_download", lambda *_, **kwargs: None)

    def verify(client, expected, progress):
        assert client.parent == store and (client / "steamcmd.exe").is_file()
        return client / "test.vpk", expected

    monkeypatch.setattr(dl, "verify_download", verify)
    monkeypatch.setattr(assets, "_unpack", fake_extract)
    dl.run_install(lambda *_: None)
    assert assets.resource_root("").parent == store
    assert (store / "bootstrap.bin").is_file() and (store / "active.json").is_file()
    assert not list(store.glob("steam-*")) and not list(store.glob("probe-*"))
    if denied:
        assert not list(preferred.iterdir())
    else:
        assert not fallback.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop resource paths")
@pytest.mark.parametrize("folder", ["CS2 Insight Agent Pro", "中文安装目录"])
def test_steamcmd_relaunch_uses_normal_ascii_directory(tmp_path, folder):
    client = tmp_path / folder / "data" / "mapfx" / "steam-test"
    client.mkdir(parents=True)
    verbatim = Path("\\\\?\\" + str(client))
    with dl._ascii_path(verbatim) as alias:
        assert alias.samefile(client)
        assert str(alias).isascii() and not str(alias).startswith("\\\\?\\")
        (alias / "check").write_bytes(b"ok")
    assert (client / "check").read_bytes() == b"ok"
    if alias != client:
        assert not alias.exists()


def test_steamcmd_bootstrap_exit_does_not_count_as_download(tmp_path, monkeypatch):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "bootstrap_log.txt").write_bytes(b"Update complete, launching...")
    monkeypatch.setattr(dl, "_own_tree", nullcontext)
    proc = SimpleNamespace(poll=lambda: 7, returncode=7)
    monkeypatch.setattr(dl.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    monkeypatch.setattr(dl.subprocess, "Popen", lambda *a, **kw: nullcontext(proc))
    with pytest.raises(RuntimeError, match="exit 7, stage self-update restart"):
        dl._download(tmp_path, lambda *_: None)
    (logs / "workshop_log.txt").write_text(f"Download item {dl.workshop.ITEM_ID} result : OK")
    dl._download(tmp_path, lambda *_: None)


def test_full_install_drive_keeps_space_error_without_filling_appdata(tmp_path, monkeypatch):
    monkeypatch.setenv("CS2_INSIGHT_BUNDLE_DATA_DIR", str(tmp_path / "install" / "data"))
    monkeypatch.setattr(dl.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
    with pytest.raises(OSError) as exc:
        dl.run_install(lambda *_: None)
    assert exc.value.errno == 28
    assert not (tmp_path / "mapfx").exists()


def test_desktop_reuses_old_cache_and_tracks_updates_across_stores(tmp_path, monkeypatch):
    monkeypatch.setattr(assets, "_unpack", fake_extract)
    assets.install(tmp_path, "111", lambda *_: None)
    old = assets.resource_root("")
    bundle = tmp_path / "app" / "data"
    monkeypatch.setenv("CS2_INSIGHT_BUNDLE_DATA_DIR", str(bundle))
    assert assets.resource_root("") == old and not bundle.exists()
    os.utime(old.parent / "active.json", (1, 1))
    assets.install(tmp_path, "112", lambda *_: None)
    updated = assets.resource_root("")
    assert updated.parent == bundle / "mapfx" and old.is_dir()
    os.utime(updated.parent / "active.json", (2, 2))
    assets.install(tmp_path, "113", lambda *_: None, store=old.parent)
    assert assets.installed(force=True)[1] == "113"
    (old.parent / "active.json").write_bytes(b"broken")
    assert assets.installed(force=True) == (updated, "112")


def test_staged_update_offline_corruption_and_retry(tmp_path, monkeypatch):
    monkeypatch.setattr(assets, "_unpack", fake_extract)
    assets.install(tmp_path, "111", lambda *_: None)
    old, version = assets.installed()
    assert version == "111" and assets.resource_root("") == old
    monkeypatch.setattr(dl, "remote_version", lambda: None)
    assert dl.status("", check_updates=True)["offline"]
    monkeypatch.setattr(dl, "remote_version", lambda: "112")
    assert dl.status("", check_updates=True)["status"] == "update"
    with monkeypatch.context() as ctx:
        def bad_install(*args):
            raise ValueError("failed extraction")
        ctx.setattr(assets, "_unpack", bad_install)
        with pytest.raises(ValueError):
            assets.install(tmp_path, "112", lambda *_: None)
    assert assets.installed(force=True) == (old, "111")
    (old / "map_materials/example.vpk").write_bytes(b"xata")
    with pytest.raises(assets.MapFxError):
        assets.installed(force=True)
    assert dl.status("")["status"] == "unrecognized"
    assets.install(tmp_path, "112", lambda *_: None)
    assert dl.status("", check_updates=True)["status"] == "ready"
    assert assets.installed()[0] != old


@pytest.mark.parametrize("key", ["../bad.bin", "map_materials/../bad.bin", "map_materials/a.exe",
                                  "map_materials/C:/bad.bin", "map_materials/con.bin", "/weather_effects/a.bin"])
def test_reject_unsafe_asset_names(tmp_path, key):
    with pytest.raises(assets.MapFxError):
        assets._asset_path(tmp_path, key)


def test_double_start_keeps_only_one_worker(monkeypatch):
    calls = []
    monkeypatch.setattr(dl.threading.Thread, "start", lambda _self: calls.append(True))
    assert dl.start() == dl.start() == {"status": "preparing"}
    dl._progress("verifying", 37)
    assert dl.status("") == {"status": "verifying", "percent": 37}
    assert len(calls) == 1


def test_verify_manifest_rejects_same_size_damage(tmp_path, monkeypatch):
    workshop = tmp_path / "steamapps/workshop"
    folder = workshop / "content/730/3856473030"
    folder.mkdir(parents=True)
    (workshop / "appworkshop_730.acf").write_text('"WorkshopItemsInstalled" { "3856473030" { "manifest" "123" } }')
    cache = tmp_path / "depotcache"
    cache.mkdir()
    (cache / "730_123.manifest").write_bytes(b"test")
    path = folder / "3856473030_dir.vpk"
    path.write_bytes(b"data")
    monkeypatch.setattr(manifest, "_file_list", lambda *_: {path.name: (4, hashlib.sha1(b"data").digest())})
    assert manifest.verify_download(tmp_path, "123", lambda *_: None) == (path, "123")
    with pytest.raises(ValueError):
        manifest.verify_download(tmp_path, "456", lambda *_: None)
    path.write_bytes(b"xata")
    with pytest.raises(ValueError):
        manifest.verify_download(tmp_path, "123", lambda *_: None)


def test_win64_bootstrap_uses_pinned_cached_exe_and_rejects_changed_copy(tmp_path, monkeypatch):
    exe = b"known x64"
    monkeypatch.setattr(dl, "_BOOT64_SHA256", hashlib.sha256(exe).hexdigest())
    calls = []

    def get(url, *args):
        calls.append(url)
        return exe

    monkeypatch.setattr(dl, "_read_archive", get)
    for i in range(3):
        if i == 2:
            (tmp_path / "bootstrap64.bin").write_bytes(b"foreign!")
        client = tmp_path / str(i)
        client.mkdir()
        assert dl._bootstrap(client, dl._UPDATE_CN) == dl._UPDATE_CN
        assert (client / "steamcmd.exe").read_bytes() == exe
    assert calls == [dl._UPDATE_CN + "/" + dl._BOOT64_ARCHIVE] * 2


def test_steamcmd_archive_hash_and_executable_are_both_required(monkeypatch):
    import io
    import zipfile
    from contextlib import contextmanager
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w") as archive:
        archive.writestr("steamcmd.exe", b"valid")
    raw = body.getvalue()

    @contextmanager
    def respond(*args, **kwargs):
        assert kwargs["trust_env"] is False
        yield SimpleNamespace(raise_for_status=lambda: None, iter_bytes=lambda: [raw])

    monkeypatch.setattr(dl.httpx, "stream", respond)
    digest = hashlib.sha256(raw).hexdigest()
    valid = hashlib.sha256(b"valid").hexdigest()
    assert dl._read_archive("unused", valid, digest) == b"valid"
    with pytest.raises(ValueError, match="digest"):
        dl._read_archive("unused", valid, "bad")
    with pytest.raises(ValueError, match="bootstrapper"):
        dl._read_archive("unused", "bad", digest)


def test_missing_win64_bootstrap_falls_back_to_standard_installer(tmp_path, monkeypatch):
    attempts = []

    def missing(url, *_):
        attempts.append(url)
        raise dl.httpx.ConnectError("offline")

    monkeypatch.setattr(dl, "_read_archive", missing)
    monkeypatch.setattr(dl, "_fetch_bootstrap", lambda: b"legacy")
    client = tmp_path / "test"
    client.mkdir()
    assert dl._bootstrap(client, dl._UPDATE_CN) is None
    assert (client / "steamcmd.exe").read_bytes() == b"legacy"
    assert attempts == [host + "/" + dl._BOOT64_ARCHIVE for host in (dl._UPDATE_CN, dl._UPDATE_GLOBAL)]


def test_mapfx_mirror_uses_available_client_route(monkeypatch):
    monkeypatch.setattr(dl.sys, "platform", "win32")
    for winner in (dl._UPDATE_CN, dl._UPDATE_GLOBAL, None):
        monkeypatch.setattr(dl, "_probe_mirror", lambda h: h if h == winner else None)
        assert dl._select_mirror() == (winner or dl._UPDATE_GLOBAL)


def test_real_steamcmd_phase_order(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    (tmp_path / "steamcmd-output.log").write_text(
        "[ 13%] Downloading update\n[ 68%] 正在下载更新", encoding="utf8")
    assert dl._state(tmp_path) == ("steam_update", 68)
    console = logs / "console_log.txt"
    (logs / "workshop_log.txt").write_text("Client version: 123")
    for message, stage in [
        ("Connecting anonymously to Steam Public...", "connecting"),
        ("Waiting for client config...", "steam_config"),
        ("Waiting for user info...", "steam_user"),
        ("Downloading item 3856473030 ...", "downloading"),
    ]:
        with console.open("a") as out:
            out.write(message + "\n")
        assert dl._state(tmp_path) == (stage, None)
    console.write_text("Waiting for user info...")
    assert dl._state(tmp_path)[0] == "steam_user"
    (logs / "workshop_log.txt").write_text("Starting Workshop download job")
    assert dl._state(tmp_path)[0] == "downloading"


@pytest.mark.parametrize("stage", ["downloading", "steam_update", "steam_config"])
def test_one_retry_preserves_staging_and_discards_old_logs(tmp_path, monkeypatch, stage):
    partial = tmp_path / "steamapps/workshop/downloads/730/3856473030/chunk"
    partial.parent.mkdir(parents=True)
    partial.write_bytes(b"part")
    logs = tmp_path / "logs"
    logs.mkdir()
    attempts, states = [], []
    monkeypatch.setattr(dl, "_ascii_path", nullcontext)
    monkeypatch.setattr(dl.time, "sleep", lambda _: None)

    def download(path, progress, host, *, content_server, deadline):
        assert content_server is None and deadline > 0
        assert path == tmp_path
        assert not (logs / "workshop_log.txt").exists()
        attempts.append(host)
        (logs / "workshop_log.txt").write_text("previous attempt")
        assert partial.read_bytes() == b"part"
        raise dl._SteamFailure(stage, "timeout")

    monkeypatch.setattr(dl, "_download", download)
    with pytest.raises(dl._SteamFailure):
        dl._run_client(tmp_path, states.append, dl._UPDATE_CN)
    assert attempts == [dl._UPDATE_CN, None if stage == "steam_update" else dl._UPDATE_CN]
    assert states == ["retrying"]


def test_steam_login_phase_reported_and_real_subscription_recovers(monkeypatch):
    def offline(progress, cs2_path, locale):
        progress("steam_user")
        raise dl._SteamFailure("steam_user", "timeout")

    monkeypatch.setattr(dl, "run_install", offline)
    monkeypatch.setattr(assets, "installed", lambda: None)
    monkeypatch.setattr(dl.workshop, "inspect_workshop", lambda _: ("missing", None))
    dl._worker()
    assert dl.status("") == {"status": "failed", "reason": "signin", "previous_ready": False}
    monkeypatch.setattr(dl.workshop, "inspect_workshop", lambda _: ("ready", SimpleNamespace(version="111")))
    assert dl.status("") == {"status": "ready"}


@pytest.mark.skipif(os.name != "nt", reason="Windows process lifetime")
def test_job_close_stops_only_the_managed_process():
    args = [dl.sys.executable, "-I", "-c", "import time; time.sleep(12)"]
    with dl.subprocess.Popen(args, creationflags=dl.subprocess.CREATE_NO_WINDOW) as proc:
        try:
            with dl._own_tree(proc):
                assert proc.poll() is None
            proc.wait(timeout=3)
            assert proc.poll() is not None
        finally:
            if proc.poll() is None:
                proc.kill()


def test_independent_update_and_content_overrides(tmp_path, monkeypatch):
    commands = []
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "workshop_log.txt").write_text("Download item 3856473030 result : OK")

    def launch(cmd, **kwargs):
        assert kwargs["shell"] is False
        commands.append(cmd)
        return nullcontext(SimpleNamespace(poll=lambda: 0, returncode=0))

    monkeypatch.setattr(dl.subprocess, "Popen", launch)
    monkeypatch.setattr(dl, "_own_tree", nullcontext)
    monkeypatch.setattr(dl.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    for host in (dl._UPDATE_CN, dl._UPDATE_GLOBAL, None):
        dl._download(tmp_path, lambda *_: None, host)
    (logs / "content_log.txt").write_text("Created download interface of type 'CDN' (2) to host st.dl.eccdnx.com (st.dl.eccdnx.com)")
    dl._download(tmp_path, lambda *_: None, dl._UPDATE_CN, content_server="st.dl.eccdnx.com")
    assert commands[3][7:13] == ["+@ForceContentServer", "st.dl.eccdnx.com",
                                 "+@ForceContentServerType", "CDN", "+@ForceContentServerHTTPS", "1"]
    assert commands[3][-6:] == commands[0][-6:]
    assert commands[0][1:3] == ["-overridepackageurl", dl._UPDATE_CN]
    assert commands[0][3:] == commands[1][1:] == commands[2][1:]
    assert commands[0][-6:] == ["+login", "anonymous", "+workshop_download_item", "730", "3856473030", "+quit"]


def test_clock_reports_real_stage_time_and_resets_when_phase_changes(monkeypatch):
    clock = [5.0]
    monkeypatch.setattr(dl.time, "monotonic", lambda: clock[0])
    dl._progress("steam_update", 5)
    clock[0] += 3
    dl._progress("steam_update", 30)
    assert dl.status("") == {"status": "steam_update", "percent": 30, "elapsed": 3}
    dl._progress("connecting")
    assert dl.status("")["elapsed"] == 0
    dl._progress("retrying")
    dl._progress("steam_config")
    assert dl.status("")["attempt"] == 2


def test_resume_after_restart_uses_only_same_manifest_item_data(tmp_path, monkeypatch):
    version = "123"
    item = dl.workshop.ITEM_ID
    name = f"{item}_000.vpk"
    files = {
        "depotcache/730_123.manifest": b"manifest",
        "steamapps/workshop/appworkshop_730.acf": b"acf",
        f"steamapps/workshop/downloads/state_730_730_{item}.patch": b"state",
        f"steamapps/workshop/downloads/730/{item}/{name}": b"data",
    }
    monkeypatch.setattr(dl, "_file_list", lambda *_: {name: (4, b"unused")})
    src = tmp_path / "steam-12345678"
    other = tmp_path / "steam-99999999"
    other.mkdir()
    for path, value in files.items():
        (src / path).parent.mkdir(parents=True, exist_ok=True)
        (src / path).write_bytes(value)
    (src / "steamcmd.exe").write_bytes(b"never copy this")
    (src / "steamapps/workshop/downloads/not-workshop.exe").write_bytes(b"never copy this")
    dl._resume(other, None)
    dl._resume(other, "124")
    assert not list(other.iterdir())
    dl._resume(other, version)
    assert {p.relative_to(other).as_posix(): p.read_bytes() for p in other.rglob("*") if p.is_file()} == files
    dl._save_partial(other, version)
    assert not dl._partial_files(other, version)
    assert len(dl._partial_files(tmp_path / "partial", version)) == 4
    restored = tmp_path / "new"
    restored.mkdir()
    dl._resume(restored, version)
    assert all((restored / name).read_bytes() == value for name, value in files.items())
    dl._clear_partial(tmp_path, version)
    assert not any(p.is_file() for p in (tmp_path / "partial").rglob("*"))


def test_resume_rejects_invalid_and_truncated_manifests(tmp_path):
    src = tmp_path / "steam-12345678"
    other = tmp_path / "steam-99999999"
    other.mkdir()
    for name in ("steamapps/workshop/downloads/state_730_730_3856473030.patch",
                 "steamapps/workshop/appworkshop_730.acf", "depotcache/730_123.manifest"):
        (src / name).parent.mkdir(parents=True, exist_ok=True)
        (src / name).write_bytes(b"not a manifest")
    dl._resume(other, "123")
    assert not list(other.iterdir())


def test_installed_version_reads_only_committed_item_in_large_library():
    details = '"WorkshopItemDetails" { "3856473030" { "manifest" "222" } }'
    first = '"123" { "manifest" "-1" }'
    target = '"3856473030" { "size" "40" "manifest" "111" }'
    assert manifest._installed_version('"WorkshopItemsInstalled" { ' + first + target + ' }' + details) == "111"
    with pytest.raises(ValueError):
        manifest._installed_version('"WorkshopItemsInstalled" { ' + first + ' }' + details)


def test_steam_client_checks_library_files_against_main_depotcache(tmp_path, monkeypatch):
    steam = tmp_path / "Steam"
    library = tmp_path / "中文游戏库"
    base = library / "steamapps/workshop"
    folder = base / "content/730/3856473030"
    folder.mkdir(parents=True)
    (base / "appworkshop_730.acf").write_text(
        '"WorkshopItemsInstalled" { "32" { "manifest" "3232" } "3856473030" { "manifest" "123" } }')
    (steam / "depotcache").mkdir(parents=True)
    (steam / "depotcache/730_123.manifest").write_bytes(b"manifest")
    path = folder / "3856473030_dir.vpk"
    path.write_bytes(b"data")
    monkeypatch.setattr(manifest, "_file_list", lambda *_: {path.name: (4, hashlib.sha1(b"data").digest())})
    monkeypatch.setattr(dl, "_desktop_client", lambda _: (steam / "steam.exe", library))
    monkeypatch.setattr(dl, "_desktop_request", lambda *_: True)
    monkeypatch.setattr(dl, "remote_version", lambda **_: "123")
    monkeypatch.setattr(dl, "_select_mirror", lambda: pytest.fail("unexpected SteamCMD"))
    monkeypatch.setattr(assets, "_unpack", fake_extract)
    monkeypatch.setattr(dl.shutil, "disk_usage", lambda _: SimpleNamespace(free=2 * 1024**3))
    dl.run_install(lambda *_: None, "cs2.exe")
    assert assets.installed(force=True)[1] == "123"
    assert path.read_bytes() == b"data"
    path.write_bytes(b"xxxx")
    assert dl._desktop_download("cs2.exe", lambda *_: None) is None
    assert assets.installed(force=True)[1] == "123"


@pytest.mark.parametrize("mode", ["ok", "stale", "failed", "queued", "rotated"])
def test_desktop_request_follows_only_current_item(tmp_path, monkeypatch, mode):
    log = tmp_path / "logs/workshop_log.txt"
    log.parent.mkdir()
    target = b"[AppID 730] Download item 3856473030 "
    log.write_bytes(target + b"result : OK\n")
    clock = [0.]
    stages = []

    def launch(args, **kwargs):
        assert args == [str(tmp_path / "steam.exe"), "-silent", "+workshop_download_item", "730", "3856473030"]
        assert kwargs["shell"] is False and kwargs["cwd"] == tmp_path
        with log.open("ab") as out:
            out.write(b"[AppID 730] Download item 999 result : OK\n")
            if mode != "stale":
                out.write(target + b"requested by app\n")
        return SimpleNamespace(poll=lambda: 0)

    def advance(_):
        clock[0] += 1801 if mode == "queued" else 1
        if mode == "rotated":
            log.unlink()
        if mode in {"ok", "failed", "rotated"}:
            with log.open("ab") as out:
                out.write(target + (b"result : Fail\n" if mode == "failed" else b"result : OK\r\n"))

    monkeypatch.setattr(dl.subprocess, "Popen", launch)
    monkeypatch.setattr(dl.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(dl.time, "sleep", advance)
    if mode == "queued":
        with pytest.raises(dl._SteamFailure, match="queue timeout"):
            dl._desktop_request(tmp_path / "steam.exe", stages.append)
    else:
        assert dl._desktop_request(tmp_path / "steam.exe", stages.append) == (mode in {"ok", "rotated"})
    assert stages == (["steam_client"] if mode == "stale" else ["steam_client", "steam_client_download"])


def test_desktop_start_passes_configured_path_and_reports_queue_timeout(monkeypatch):
    def install(progress, path, locale):
        assert path == "configured cs2.exe"
        progress("steam_client_download")
        raise dl._SteamFailure("steam_client_download", "client queue timeout")

    monkeypatch.setattr(dl, "run_install", install)
    dl._worker("configured cs2.exe")
    assert dl.status("")["reason"] == "client_queue"


@pytest.mark.parametrize("outcome", ["refused", "unavailable", "queued"])
def test_desktop_handoff_never_duplicates_a_queued_download(tmp_path, monkeypatch, outcome):
    desktop = tmp_path / "Steam/steam.exe"
    attempts = []
    monkeypatch.setattr(dl.shutil, "disk_usage", lambda _: SimpleNamespace(free=2 * 1024**3))
    monkeypatch.setattr(dl, "_desktop_client", lambda path: (desktop, tmp_path))
    monkeypatch.setattr(dl, "remote_version", lambda **kw: "123")
    monkeypatch.setattr(dl, "_select_mirror", lambda: None)
    monkeypatch.setattr(dl, "_bootstrap", lambda *_: None)
    monkeypatch.setattr(dl, "_run_client", lambda *args: attempts.append("anonymous"))
    monkeypatch.setattr(dl, "verify_download", lambda client, version, progress: (client / "pack", version))
    monkeypatch.setattr(assets, "_unpack", fake_extract)

    def request(exe, progress):
        assert exe == desktop
        attempts.append("desktop")
        if outcome == "queued":
            raise dl._SteamFailure("steam_client_download", "client queue timeout")
        if outcome == "unavailable":
            raise PermissionError("cannot start Steam")
        return False

    monkeypatch.setattr(dl, "_desktop_request", request)
    if outcome == "queued":
        with pytest.raises(dl._SteamFailure, match="queue timeout"):
            dl.run_install(lambda *_: None, "cs2.exe")
        assert attempts == ["desktop"] and assets.installed() is None
    else:
        dl.run_install(lambda *_: None, "cs2.exe")
        assert attempts == ["desktop", "anonymous"]
        assert assets.installed(force=True)[1] == "123"


def test_english_skips_all_workshop_probes_even_on_chinese_update_mirror(monkeypatch):
    monkeypatch.setattr(dl, "_probe_content", lambda _: pytest.fail("unexpected probe"))
    assert dl._content_routes("en") == [None, None]


def test_mainland_ranks_healthy_servers_and_never_uses_default(monkeypatch):
    a, legacy, b, c, *_ = dl._CN_CONTENT_SERVERS
    monkeypatch.setattr(dl, "_probe_content", {a: 0.4, b: 0.1, c: 0.2, legacy: 0.05}.get)
    assert dl._content_routes("zh") == [b, c, a, legacy]
    monkeypatch.setattr(dl, "_probe_content", {c: 0.1}.get)
    assert dl._content_routes("zh") == [c, c]
    monkeypatch.setattr(dl, "_probe_content", lambda _: None)
    with pytest.raises(dl._SteamFailure, match="mainland"):
        dl._content_routes("zh")


def test_mainland_retry_uses_next_server_and_keeps_staging(tmp_path, monkeypatch):
    a, b, *_ = dl._CN_CONTENT_SERVERS
    monkeypatch.setattr(dl, "_probe_content", {a: 0.1, b: 0.2}.get)
    monkeypatch.setattr(dl, "_ascii_path", nullcontext)
    monkeypatch.setattr(dl.time, "sleep", lambda _: None)
    (tmp_path / "logs").mkdir()
    attempts, phases = [], []

    def transfer(client, progress, host, *, content_server, deadline):
        marker = client / "logs/content_log.txt"
        assert not marker.exists()
        attempts.append((host, content_server, deadline))
        if len(attempts) == 1:
            marker.write_text("old")
            (client / "stage").write_text("preserved")
            raise dl._SteamFailure("downloading", "failed")
        assert (client / "stage").read_text() == "preserved"

    monkeypatch.setattr(dl, "_download", transfer)
    dl._run_client(tmp_path, phases.append, dl._UPDATE_GLOBAL, "zh")
    assert [(host, server) for host, server, _ in attempts] == [(dl._UPDATE_GLOBAL, a), (dl._UPDATE_GLOBAL, b)]
    assert attempts[0][2] == attempts[1][2]
    assert phases == ["steam_routes", "retrying"]


def test_only_builtin_cdn_is_accepted(tmp_path):
    with pytest.raises(ValueError, match="Unknown Workshop"):
        dl._download(tmp_path, lambda *_: None, content_server="example.org")


def test_download_api_captures_display_language_and_falls_back_to_config(monkeypatch):
    from app.api import config as api
    monkeypatch.setattr(api, "load_config", lambda: SimpleNamespace(cs2_path="cs2", locale="en"))
    monkeypatch.setattr(dl, "start", lambda path, locale: (path, locale))
    assert api.download_mapfx(locale="zh") == ("cs2", "zh")
    assert api.download_mapfx() == ("cs2", "en")


def test_client_path_works_without_probing_mainland_servers(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "_desktop_download", lambda *_: (tmp_path / "item", "456"))
    monkeypatch.setattr(dl, "_probe_content", lambda _: pytest.fail("unexpected probe"))
    monkeypatch.setattr(dl.shutil, "disk_usage", lambda _: SimpleNamespace(free=2 * 1024**3))
    monkeypatch.setattr(assets, "_unpack", fake_extract)
    dl.run_install(lambda *_: None, "cs2", "zh")
    assert assets.installed()[1] == "456"


def test_mainland_rejects_unconfirmed_or_switched_host(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    host = dl._CN_CONTENT_SERVERS[0]
    assert not dl._check_content_host(tmp_path, host)
    selected = f"Created download interface of type 'CDN' (2) to host {host} ({host})\n"
    (logs / "content_log.txt").write_text(selected)
    assert dl._check_content_host(tmp_path, host)
    (logs / "content_log.txt").write_text(selected + selected.replace(host, "other.example.org"))
    with pytest.raises(dl._SteamFailure, match="unexpected content server"):
        dl._check_content_host(tmp_path, host)


def test_update_retires_only_unreferenced_app_packs(tmp_path, monkeypatch):
    monkeypatch.setattr(assets, "_unpack", fake_extract)
    assets.install(tmp_path, "111", lambda *_: None)
    old, _ = assets.installed()
    store = old.parent
    for name in ["steam-partial", "subscribed-123", "pack-user", "pack-" + "a" * 32]:
        other = store / name
        other.mkdir()
        (other / "keep.txt").write_text("user")
    # The active version still serves as a rollback point if publication fails.
    replace = Path.replace
    with monkeypatch.context() as ctx:
        def reject_pointer(path, dest):
            if dest == store / "active.json":
                raise PermissionError("pointer is locked")
            return replace(path, dest)
        ctx.setattr(Path, "replace", reject_pointer)
        with pytest.raises(PermissionError):
            assets.install(tmp_path, "222", lambda *_: None, store=store)
    assert assets.installed(force=True) == (old, "111")
    assert not list(store.glob("staging-*")) and not list(store.glob("pack-*.json"))
    assets.install(tmp_path, "222", lambda *_: None, store=store)
    assert not old.exists()
    assert assets.installed(force=True)[1] == "222"
    assert len(list(store.glob("*/keep.txt"))) == 4


def test_active_reader_pins_version_across_update_and_startup_retries(tmp_path, monkeypatch):
    monkeypatch.setattr(assets, "_unpack", fake_extract)
    assets.install(tmp_path, "111", lambda *_: None)
    with assets.resource_session():
        old = assets.resource_root("")
        assets.install(tmp_path, "222", lambda *_: None)
        assert assets.installed(force=True)[1] == "222"
        with assets.resource_session():
            assert assets.resource_root("") == old
            assert (old / "weather_effects/example.vpk").read_bytes() == b"data"
        assets.cleanup_obsolete()
        assert (old / "index.json").is_file()
    current = assets.resource_root("")
    assert current != old
    assets.cleanup_obsolete()
    assert not old.exists()
    assert assets.installed(force=True) == (current, "222")


def test_cleanup_recovers_from_locked_file_and_never_uses_bad_pointer(tmp_path, monkeypatch):
    monkeypatch.setattr(assets, "_unpack", fake_extract)
    assets.install(tmp_path, "111", lambda *_: None)
    old = assets.resource_root("")
    unlink = Path.unlink
    with monkeypatch.context() as ctx:
        def lock_file(path, *args, **kwargs):
            if path == old / "weather_effects/example.vpk":
                raise PermissionError("busy")
            return unlink(path, *args, **kwargs)
        ctx.setattr(Path, "unlink", lock_file)
        assets.install(tmp_path, "222", lambda *_: None)
    current, version = assets.installed(force=True)
    assert version == "222" and (old / ".retired-index.json").exists()
    pointer = current.parent / "active.json"
    good = pointer.read_bytes()
    pointer.write_bytes(b"broken")
    assets.cleanup_obsolete()
    assert old.is_dir() and current.is_dir()
    pointer.write_bytes(good)
    assets.cleanup_obsolete()
    assert not old.exists() and assets.installed(force=True) == (current, "222")


def test_cleanup_does_not_remove_packs_with_foreign_data_or_pending_publication(tmp_path, monkeypatch):
    monkeypatch.setattr(assets, "_unpack", fake_extract)
    assets.install(tmp_path, "111", lambda *_: None)
    old = assets.resource_root("")
    (old / "extra.txt").write_text("keep")
    (old / "personal").mkdir()
    assets.install(tmp_path, "222", lambda *_: None)
    pending = assets.resource_root("")
    pending.with_suffix(".json").write_text("in progress")
    assets.install(tmp_path, "333", lambda *_: None)
    assert assets.installed(force=True)[1] == "333"
    assert (old / "extra.txt").read_text() == "keep"
    (old / "extra.txt").unlink()
    assets.cleanup_obsolete()
    assert (old / "personal").is_dir()
    for pack in (old, pending):
        assert (pack / "index.json").is_file()
        assert (pack / "weather_effects/example.vpk").is_file()


def test_corrupt_active_payload_defers_cleanup_until_reverified(tmp_path, monkeypatch):
    monkeypatch.setattr(assets, "_unpack", fake_extract)
    assets.install(tmp_path, "111", lambda *_: None)
    with assets.resource_session():
        old = assets.resource_root("")
        assets.install(tmp_path, "222", lambda *_: None)
    current, _ = assets.installed()
    damaged = current / "weather_effects/example.vpk"
    damaged.write_bytes(b"oops")
    assets.cleanup_obsolete()
    assert (old / "index.json").is_file()
    damaged.write_bytes(b"data")
    assets.cleanup_obsolete()
    assert not old.exists()
    assert assets.installed(force=True) == (current, "222")


def test_cleanup_does_not_follow_linked_pack(tmp_path, monkeypatch):
    monkeypatch.setattr(assets, "_unpack", fake_extract)
    assets.install(tmp_path, "111", lambda *_: None)
    current, _ = assets.installed()
    outside = tmp_path / "other"
    outside.mkdir()
    fake_extract(tmp_path, outside, "111", None)
    link = current.parent / ("pack-" + "a" * 32)
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(outside), str(link))
    else:
        link.symlink_to(outside, target_is_directory=True)
    try:
        assets.cleanup_obsolete()
        assert (outside / "index.json").is_file()
        assert (link / "weather_effects/example.vpk").read_bytes() == b"data"
    finally:
        if link.is_junction():
            link.rmdir()
        else:
            link.unlink()


def test_subscription_preflight_checks_real_layer_status(tmp_path, monkeypatch):
    from app import mapfx_sand
    from app.recording import mapfx

    monkeypatch.setattr(mapfx, "_local_pack", lambda _: {
        "root": None, "subscription": object(), "scene_layers": True, "sand_supported": True,
    })
    monkeypatch.setattr(assets, "resource_root", lambda _: tmp_path)
    profile = {"status": "candidate_requires_in_game_gate", "loose_outer_replacements": []}
    monkeypatch.setattr(mapfx_sand, "sand_profile", lambda root, name: {"maps": {name: profile}})
    batch = mapfx.MapFxBatch("", mapfx.SceneSelection("fx2.sand.dry.000"), {})
    assert batch.inspect("de_dust2")["reason_code"] == "unconfirmed_scene"


@pytest.mark.parametrize("desktop", [True, False])
def test_steamcmd_needs_space_for_both_copies_only_on_fallback(tmp_path, monkeypatch, desktop):
    monkeypatch.setattr(dl.shutil, "disk_usage", lambda _: SimpleNamespace(free=2 * 1024**3 - 1))
    monkeypatch.setattr(dl, "remote_version", lambda **_: pytest.fail("not enough space for SteamCMD"))
    monkeypatch.setattr(dl, "_desktop_download", lambda *_: (tmp_path, "41") if desktop else None)
    installed = []
    monkeypatch.setattr(assets, "install", lambda path, version, *_a, **_k: installed.append(version))
    if desktop:
        dl.run_install(lambda *_: None)
        assert installed == ["41"]
    else:
        with pytest.raises(OSError) as error:
            dl.run_install(lambda *_: None)
        assert error.value.errno == 28
        assert installed == []
