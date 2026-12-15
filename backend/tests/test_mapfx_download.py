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
    monkeypatch.setattr(dl, "_fetch_bootstrap", lambda: b"test bootstrap")
    monkeypatch.setattr(dl, "_ascii_path", nullcontext)
    monkeypatch.setattr(dl, "_download", lambda *_: None)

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
