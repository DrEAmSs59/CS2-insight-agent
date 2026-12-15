"""MapFX download state, staged installation and offline behavior."""
import hashlib
import json

import pytest

from app import mapfx_assets as assets, mapfx_download as dl, mapfx_manifest as manifest


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(assets, "get_data_dir", lambda: tmp_path)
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
