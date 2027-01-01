"""MapFX installation checks must stay in the configured library and never touch Steam."""

import hashlib
import json
import struct
import sys
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import mapfx_assets as assets, mapfx_download as dl, mapfx_workshop as fx
from app.api import config
from test_chroma_main_map import _make_inline_vpk


def inner_pack(data=b"payload", corrupt=False, *, members=()):
    keys = [*(f"{root}/example.bin" for root in sorted(fx.ROOTS)), *members]
    files = {key: {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()} for key in keys}
    if corrupt:
        files["map_materials/example.bin"]["sha256"] = "0" * 64
    catalog = json.dumps(dict(app_id=730, resource_root="mapfx", schema_version=1, files=files)).encode()
    return _make_inline_vpk({
        "addoninfo.txt": (b"", b"addon"), "mapfx/index.json": (b"", catalog),
        **{f"mapfx/{name}": (data[:2], data[2:]) for name in files},
    })


BODY = inner_pack()


def varint(value):
    return bytes([(value & 127) | 128]) + varint(value >> 7) if value >= 128 else bytes([value])


def field(tag, value):
    if isinstance(value, bytes):
        return varint(tag * 8 + 2) + varint(len(value)) + value
    return varint(tag * 8) + varint(value)


def publish(folder, version=111, depot=None):
    rows = b""
    total = 0
    for path in folder.iterdir():
        data = path.read_bytes()
        rows += field(1, field(1, path.name.encode()) + field(2, len(data)) + field(5, hashlib.sha1(data).digest()))
        total += len(data)
    meta = field(1, 730) + field(2, version) + field(5, total)
    acf = folder.parents[2] / "appworkshop_730.acf"
    acf.write_text('"WorkshopItemsInstalled" { "%s" { "manifest" "%s" } } '
                   '"WorkshopItemDetails" { "%s" { "manifest" "999" } }' % (fx.ITEM_ID, version, fx.ITEM_ID))
    cache = (depot or folder.parents[4]) / "depotcache"
    cache.mkdir(parents=True, exist_ok=True)
    manifest = cache / f"730_{version}.manifest"
    manifest.write_bytes(struct.pack("<II", 0x71F617D0, len(rows)) + rows
                         + struct.pack("<II", 0x1F4812BE, len(meta)) + meta)
    return manifest


def make_library(root):
    apps = root / "steamapps"
    exe = apps / "common/Counter-Strike Global Offensive/game/bin/win64/cs2.exe"
    exe.parent.mkdir(parents=True)
    exe.touch()
    return exe, apps / "workshop/content/730" / fx.ITEM_ID


def write_outer(folder, volume=0, name=b"map_visual_effects", body=BODY):
    folder.mkdir(parents=True, exist_ok=True)
    index = folder / f"{fx.ITEM_ID}_dir.vpk"
    part = folder / f"{fx.ITEM_ID}_{volume:03d}.vpk"
    prefix = b"addon data"
    row = struct.pack("<IHHIIH", zlib.crc32(body), 2, volume, len(prefix), len(body) - 2, 65535)
    tree = b"vpk\0materials\0" + name + b"\0" + row + body[:2] + b"\0\0\0"
    payload = prefix + body[2:]
    inline = volume == 0x7FFF
    header = struct.pack("<7I", 0x55AA1234, 2, len(tree), len(payload) if inline else 0, 0, 0, 0)
    index.write_bytes(header + tree + (payload if inline else b""))
    if not inline:
        part.write_bytes(payload)
    publish(folder)
    return index, part


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setenv("CS2_INSIGHT_DATA_DIR", str(tmp_path / "appdata"))
    monkeypatch.delenv("CS2_INSIGHT_BUNDLE_DATA_DIR", raising=False)
    monkeypatch.setattr(fx, "_steam_install_from_registry", lambda: None)
    monkeypatch.setattr(assets, "_steam_session", None)
    monkeypatch.setattr(dl, "_job", {})
    fx._verify_copy.cache_clear()
    yield
    fx._verify_copy.cache_clear()


def test_endpoint_tracks_saved_path_only(tmp_path, monkeypatch):
    monkeypatch.setenv("CS2_INSIGHT_DATA_DIR", str(tmp_path / "appdata"))
    monkeypatch.delenv("CS2_INSIGHT_BUNDLE_DATA_DIR", raising=False)
    exe, folder = make_library(tmp_path / "Steam 主库")
    other_exe, other_folder = make_library(tmp_path / "other")
    write_outer(other_folder)
    write_outer(exe.parents[2] / "csgo_addons/vpks" / fx.ITEM_ID)
    write_outer(folder.parent / "3855994760")
    cfg = SimpleNamespace(cs2_path=str(exe))
    monkeypatch.setattr(config, "load_config", lambda: cfg)
    assert config.get_mapfx_status() == {"status": "missing"}
    assert not folder.exists()
    cfg.cs2_path = f'"{other_exe}"'
    assert config.get_mapfx_status() == {"status": "ready"}
    cfg.cs2_path = ""
    assert config.get_mapfx_status() == {"status": "invalid_path"}


def test_invalid_executable_or_layout(tmp_path):
    exe, folder = make_library(tmp_path)
    write_outer(folder)
    for wrong in (tmp_path / "cs2.exe", exe.with_name("another.exe")):
        wrong.touch()
        assert fx.mapfx_status(str(wrong)) == "invalid_path"
    exe.unlink()
    assert fx.mapfx_status(str(exe)) == "invalid_path"


@pytest.mark.parametrize("present", [0, 5, 6])
def test_soaked_requires_six_indexed_maps_in_cache_and_subscription(tmp_path, monkeypatch, present):
    exe, folder = make_library(tmp_path)
    members = list(fx.soaked_members())
    assert len(members) == 6 and {Path(k).stem for k in members} == {
        "de_anubis", "de_cache", "de_dust2", "de_inferno", "de_mirage", "de_nuke"
    }
    extra = ["weather_effects/scene_v2/soaked/de_ancient.json"] if present == 5 else []
    package = inner_pack(members=[*fx.scene_members(), *members[:present], *extra])
    index, _ = write_outer(folder, body=package)
    monkeypatch.setattr(dl, "remote_version", lambda: None)
    expected = present == 6
    assert dl.status(str(exe)) == {"status": "ready"}
    steam = dl.status(str(exe), check_updates=True)
    assert steam["source"] == "steam" and steam["scene_layers"]
    assert steam["soaked_supported"] is expected and not steam["dynamic_shadows_supported"]

    cache = tmp_path / "installed"
    checksum = fx.read_pack(index, cache)
    assets._verify(cache, checksum)
    monkeypatch.setattr(assets, "installed", lambda: (cache, "111"))
    # Loose extras do not upgrade an older, valid pack.
    for key in members[present:]:
        dest = cache / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.touch()
    cached = dl.status(str(exe), check_updates=True)
    assert cached == {**steam, "source": "cache"}
    if expected:
        (cache / members[-1]).unlink()
        assert not fx.has_soaked_assets(cache)


@pytest.mark.parametrize("present", [0, 14, 15, 16, 17, 18, 19])
def test_sand_is_a_single_capability_for_both_palettes(tmp_path, monkeypatch, present):
    exe, folder = make_library(tmp_path)
    members = list(fx.sand_members(haze=True))
    assert len(set(members)) == 19 and members[:17] == list(fx.sand_members(flow=True))
    assert members[:15] == list(fx.sand_members())
    assert members == list(fx.sand_members(flow=True, haze=True))
    package = inner_pack(members=[*fx.scene_members(), *members[:present]])
    index, _ = write_outer(folder, body=package)
    monkeypatch.setattr(dl, "remote_version", lambda: None)
    steam = dl.status(str(exe), check_updates=True)
    assert steam["source"] == "steam" and steam["scene_layers"]
    assert steam["sand_supported"] is (present in (15, 17, 19))
    assert "industrial_supported" not in steam
    cache = tmp_path / "installed"
    assets._verify(cache, fx.read_pack(index, cache))
    monkeypatch.setattr(assets, "installed", lambda: (cache, "111"))
    for key in members[present:]:
        dest = cache / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.touch()
    assert dl.status(str(exe), check_updates=True) == {**steam, "source": "cache"}
    if present == 19:
        (cache / members[-1]).unlink()
        assert not fx.has_sand_assets(cache)
    (cache / members[14]).unlink()
    assert not fx.has_sand_assets(cache)


@pytest.mark.parametrize("recipe,missing", [
    ("FLOW_RECIPE", (15, 16)),
    ("HAZE_RECIPE", (17, 18)),
    ("HAZE_RECIPE", (15, 16)),
    ("HAZE_RECIPE", (15, 16, 17, 18)),
    ("HAZE_RECIPE", (15,)),
    ("HAZE_RECIPE", (16,)),
    ("HAZE_RECIPE", (17,)),
    ("HAZE_RECIPE", (18,)),
    ("HAZE_RECIPE", ()),
    ("MAP_FOG_RECIPE", (15, 16, 17, 18)),
    ("MAP_FOG_RECIPE", (17, 18)),
    ("MAP_FOG_RECIPE", ()),
    ("AIR_RECIPE", (15, 16, 17, 18)),
    ("AIR_RECIPE", (17, 18)),
    ("AIR_RECIPE", ()),
    ("SCATTER_RECIPE", (15, 16)),
    ("SCATTER_RECIPE", (17, 18)),
    ("SCATTER_RECIPE", ()),
    ("FINE_RECIPE", (15, 16, 17, 18, 19)),
    ("FINE_RECIPE", (17, 18)),
    ("FINE_RECIPE", (19,)),
    ("FINE_RECIPE", ()),
    ("THIN_RECIPE", (15, 16, 17, 18, 19)),
    ("THIN_RECIPE", (19,)),
    ("THIN_RECIPE", ()),
    ("WARMER_RECIPE", (15, 16, 17, 18, 19)),
    ("WARMER_RECIPE", (19,)),
    ("WARMER_RECIPE", ()),
    ("AMBER_RECIPE", (15, 16, 17, 18, 19)),
    ("AMBER_RECIPE", (19,)),
    ("AMBER_RECIPE", ()),
    ("CLEAR_AMBER_RECIPE", (15, 16, 17, 18, 19)),
    ("CLEAR_AMBER_RECIPE", (19,)),
    ("CLEAR_AMBER_RECIPE", ()),
    ("REGIONAL_RECIPE", (15, 16, 17, 18, 19)),
    ("REGIONAL_RECIPE", (19,)),
    ("REGIONAL_RECIPE", ()),
    ("TERRACOTTA_RECIPE", (19,)),
    ("TERRACOTTA_RECIPE", (20, 21, 22, 23)),
    ("TERRACOTTA_RECIPE", (20,)),
    ("TERRACOTTA_RECIPE", (21,)),
    ("TERRACOTTA_RECIPE", (22,)),
    ("TERRACOTTA_RECIPE", (23,)),
    ("TERRACOTTA_RECIPE", ()),
    ("CLOUD_RECIPE", (20, 21, 22, 23)),
    ("CLOUD_RECIPE", (24, 25, 26)),
    ("CLOUD_RECIPE", (24,)),
    ("CLOUD_RECIPE", (25,)),
    ("CLOUD_RECIPE", (26,)),
    ("CLOUD_RECIPE", ()),
    ("INFERNO_CLOUD_RECIPE", (24, 25, 26)),
    ("INFERNO_CLOUD_RECIPE", (25,)),
    ("INFERNO_CLOUD_RECIPE", ()),
    ("HALF_CLOUD_RECIPE", (24, 25, 26)),
    ("HALF_CLOUD_RECIPE", (25,)),
    ("HALF_CLOUD_RECIPE", ()),
    ("EXTENDED_CLOUD_RECIPE", (24, 25, 26)),
    ("EXTENDED_CLOUD_RECIPE", (24,)),
    ("EXTENDED_CLOUD_RECIPE", ()),
    ("CACHE_SOFT_RECIPE", ()),
    ("CACHE_SOFT_RECIPE", (37, 38, 39)),
    *(("CACHE_SOFT_RECIPE", (i,)) for i in range(35, 40)),
    ("CACHE_TEAL_RECIPE", ()),
    ("CACHE_TEAL_RECIPE", (37, 38, 39)),
    ("CACHE_TEAL_RECIPE", tuple(range(35, 40))),
    *(("CACHE_TEAL_RECIPE", (i,)) for i in range(35, 40)),
    ("CACHE_FOG_RECIPE", ()),
    ("CACHE_FOG_RECIPE", (36,)),
    ("CACHE_FOG_RECIPE", (35,)),
    ("CACHE_FOG_RECIPE", (35, 36)),
    ("NUKE_GROUND_RECIPE", ()),
    ("NUKE_GROUND_RECIPE", (35,)),
    ("NUKE_GROUND_RECIPE", (34,)),
    ("NUKE_GROUND_RECIPE", tuple(range(27, 36))),
    ("NUKE_FOG_RECIPE", ()),
    ("NUKE_FOG_RECIPE", tuple(range(27, 35))),
    ("NUKE_FOG_RECIPE", (34,)),
    ("MIST_RECIPE", ()),
    ("MIST_RECIPE", tuple(range(27, 35))),
    *(("MIST_RECIPE", (i,)) for i in range(24, 35)),
])
def test_sand_recipe_requires_every_indexed_layer(tmp_path, monkeypatch, recipe, missing):
    from app import mapfx_sand

    data = b"fixture recipe"
    monkeypatch.setattr(mapfx_sand, recipe, hashlib.sha256(data).hexdigest())
    exe, folder = make_library(tmp_path)
    fine = recipe in {"FINE_RECIPE", "THIN_RECIPE", "WARMER_RECIPE", "AMBER_RECIPE",
                      "CLEAR_AMBER_RECIPE", "REGIONAL_RECIPE"}
    members = list(fx.sand_members(flow=True, haze=recipe != "FLOW_RECIPE", fine=fine,
                                   terracotta=recipe == "TERRACOTTA_RECIPE",
                                   ground_cloud=recipe.endswith("CLOUD_RECIPE"),
                                   mist=recipe in {"MIST_RECIPE", "NUKE_FOG_RECIPE"},
                                   nuke_ground=recipe == "NUKE_GROUND_RECIPE",
                                   cache_fog=recipe == "CACHE_FOG_RECIPE",
                                   cache_teal=recipe in {"CACHE_TEAL_RECIPE", "CACHE_SOFT_RECIPE"}))
    if recipe in {"CACHE_TEAL_RECIPE", "CACHE_SOFT_RECIPE"}:
        assert [Path(key).name for key in members[37:]] == [
            "cache.vpost_c", "cache_flow.vpcf_c", "cache_grain.vpcf_c"]
    included = [key for i, key in enumerate(members) if i not in missing]
    index, _ = write_outer(folder, body=inner_pack(data, members=[*fx.scene_members(), *included]))
    status, copy = fx.inspect_workshop(str(exe))
    assert status == "ready" and fx.supports_sand(copy) is (not missing)
    cache = tmp_path / "installed"
    assets._verify(cache, fx.read_pack(index, cache))
    # A complete set on disk cannot upgrade an incomplete manifest.
    for i in missing:
        (cache / members[i]).write_bytes(data)
    assert fx.has_sand_assets(cache) is (not missing)


@pytest.mark.parametrize("volume", [0, 2, 0x7FFF])
def test_vpk_uses_directory_entry_and_preload(tmp_path, volume):
    exe, folder = make_library(tmp_path)
    write_outer(folder, volume)
    assert fx.mapfx_status(str(exe)) == "ready"
    assert fx.mapfx_status(str(exe)) == "ready"
    assert fx._verify_copy.cache_info().hits == 1


def test_partial_update_and_removed_files(tmp_path):
    exe, folder = make_library(tmp_path)
    index, part = write_outer(folder)
    full = part.read_bytes()
    part.unlink()
    assert fx.mapfx_status(str(exe)) == "incomplete"
    part.write_bytes(full[:-3])
    assert fx.mapfx_status(str(exe)) == "incomplete"
    part.write_bytes(full)
    assert fx.mapfx_status(str(exe)) == "ready"
    replacement = part.with_suffix(".part")
    replacement.write_bytes(full[:-1] + b"!")
    replacement.replace(part)
    assert fx.mapfx_status(str(exe)) == "unrecognized"
    index.write_bytes(b"truncated")
    assert fx.mapfx_status(str(exe)) == "incomplete"
    index.unlink()
    assert fx.mapfx_status(str(exe)) == "incomplete"


def test_wrong_pack_does_not_count(tmp_path):
    exe, folder = make_library(tmp_path)
    write_outer(folder, name=b"other_pack")
    assert fx.mapfx_status(str(exe)) == "unrecognized"


def test_large_inline_data_is_not_mistaken_for_an_oversized_index(tmp_path):
    exe, folder = make_library(tmp_path)
    body = inner_pack(b"!" * (1024 * 1024 + 1))
    write_outer(folder, 0x7FFF, body=body)
    assert fx.mapfx_status(str(exe)) == "ready"


def test_changed_subscription_and_remote_version(tmp_path, monkeypatch):
    exe, folder = make_library(tmp_path)
    write_outer(folder)
    remote = "111"
    monkeypatch.setattr(dl, "remote_version", lambda: remote)

    def status():
        return dl.status(str(exe), check_updates=True)

    assert status() == dict(status="ready", scene_layers=False, source="steam", manifest="111", offline=False)
    assert not (tmp_path / "appdata").exists()
    old = assets.resource_root(str(exe))
    assert (old / "weather_effects/example.bin").read_bytes() == b"payload"
    remote = "222"
    assert status()["status"] == "update"
    with assets.resource_session():
        assert assets.resource_root(str(exe)) == old
        write_outer(folder, body=inner_pack(b"updated data"))
        publish(folder, version=222)
        assert status() == dict(status="ready", scene_layers=False, source="steam", manifest="222", offline=False)
        assert assets.resource_root(str(exe)) == old
    new = assets.resource_root(str(exe))
    assert new != old and (new / "weather_effects/example.bin").read_bytes() == b"updated data"
    remote = None
    assert status() == dict(status="ready", scene_layers=False, source="steam", manifest="222", offline=True)
    assert not (tmp_path / "appdata/mapfx/active.json").exists()


def test_require_installed_manifest_and_detect_manifest_changes(tmp_path, monkeypatch):
    exe, folder = make_library(tmp_path / "game")
    write_outer(folder)
    steam = tmp_path / "steam"
    monkeypatch.setattr(fx, "_steam_install_from_registry", lambda: steam)
    manifest = publish(folder, version=222, depot=steam)
    assert fx.mapfx_status(str(exe)) == "ready"
    manifest.write_bytes(manifest.read_bytes()[:-1])
    assert fx.mapfx_status(str(exe)) == "unrecognized"
    manifest.unlink()
    assert fx.mapfx_status(str(exe)) == "incomplete"
    with pytest.raises(assets.MapFxError):
        assets.resource_root(str(exe))
    publish(folder, version=222)
    assert fx.mapfx_status(str(exe)) == "ready"
    (folder.parents[2] / "appworkshop_730.acf").write_text(
        '"WorkshopItemDetails" { "%s" { "manifest" "222" } }' % fx.ITEM_ID)
    assert fx.mapfx_status(str(exe)) == "unrecognized"


def test_bad_inner_sha_rejected_even_with_matching_steam_checksums(tmp_path):
    exe, folder = make_library(tmp_path)
    write_outer(folder, body=inner_pack(corrupt=True))
    assert fx.mapfx_status(str(exe)) == "unrecognized"
    with pytest.raises(assets.MapFxError):
        assets.resource_root(str(exe))
    assert not (tmp_path / "appdata").exists()


def test_install_supersedes_subscription_without_interrupting_reader(tmp_path):
    exe, folder = make_library(tmp_path)
    index, _ = write_outer(folder)
    with assets.resource_session():
        old = assets.resource_root(str(exe))
        assets.install(index, "111", lambda *_: None)
        assert assets.resource_root(str(exe)) == old
        assert (old / "weather_effects/example.bin").read_bytes() == b"payload"
    assert not old.exists()
    assert assets.resource_root("") != old
    assert dl.status("")["status"] == "ready"
    assert fx.mapfx_status(str(exe)) == "ready"
