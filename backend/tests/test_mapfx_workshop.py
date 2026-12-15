"""MapFX installation checks must stay in the configured library and never touch Steam."""

import hashlib
import struct
import sys
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import mapfx_workshop as fx
from app.api import config

BODY = b"synthetic MapFX payload"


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
    return index, part


@pytest.fixture(autouse=True)
def expected_pack(monkeypatch):
    monkeypatch.setattr(fx, "PACK_BYTES", len(BODY))
    monkeypatch.setattr(fx, "PACK_SHA256", hashlib.sha256(BODY).hexdigest())
    fx._pack_digest.cache_clear()
    yield
    fx._pack_digest.cache_clear()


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


@pytest.mark.parametrize("volume", [0, 2, 0x7FFF])
def test_vpk_uses_directory_entry_and_preload(tmp_path, volume):
    exe, folder = make_library(tmp_path)
    write_outer(folder, volume)
    assert fx.mapfx_status(str(exe)) == "ready"
    assert fx.mapfx_status(str(exe)) == "ready"
    assert fx._pack_digest.cache_info().hits == 1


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


def test_large_inline_data_is_not_mistaken_for_an_oversized_index(tmp_path, monkeypatch):
    exe, folder = make_library(tmp_path)
    body = b"!" * (4 * 1024 * 1024 + 1)
    monkeypatch.setattr(fx, "PACK_BYTES", len(body))
    monkeypatch.setattr(fx, "PACK_SHA256", hashlib.sha256(body).hexdigest())
    write_outer(folder, 0x7FFF, body=body)
    assert fx.mapfx_status(str(exe)) == "ready"
