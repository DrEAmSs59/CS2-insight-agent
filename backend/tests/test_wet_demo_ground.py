"""Wet footprints come from the pinned physics, not the visible rain or a map rectangle."""
from hashlib import sha256
import os
from pathlib import Path
import struct
from types import SimpleNamespace

import pytest

from app import wet_demo_ground as wet
from app.mapfx_scene import parse_scene
from app.snow_demo_footsteps import TRIANGLE


def _parts(*, changed, bad_index=False, moved=False, ambiguous=False):
    """Synthetic KV3 v5 lanes with one unaligned mesh, one altered face."""
    names = b"unused\0m_Mesh\0m_vMin\0m_vMax\0m_Materials\0"
    marker = [1, 2, 3, 3, 3, 4] if changed else [1, 2, 3, 4]
    materials = [7] * 256
    if changed:
        materials[-1] = 23
    words = [*marker, len(materials), *materials]
    faces = struct.pack("<3I", 0, 1, 2) * 255 + struct.pack("<3I", 1, 3, 4 if bad_index else 2)
    vertices = struct.pack("<12f", 0, 0, 0, 16, 0, 1, 0, 16, 0, 16, 16, 2 if moved else 1)
    blobs = [faces if ambiguous else b"\x99", faces, vertices]
    lengths = [len(b) for b in blobs]
    data = b"\0" * 8 + struct.pack(f"<{len(words)}I", *words) + struct.pack("<3I", *lengths)
    header = bytearray(120)
    struct.pack_into("<I", header, 28, len(names))
    struct.pack_into("<II", header, 56, 3, sum(lengths))
    struct.pack_into("<6I", header, 88, 1, 0, len(words), 0, 0, 1)
    return iter((header, names, data + b"\x00\xdd\xee\xff", b"".join(blobs), b""))


def test_only_relabelled_triangle_contributes_at_the_contact_height(monkeypatch):
    monkeypatch.setattr(wet, "physics_parts", lambda b: _parts(changed=b == b"wet"))
    ground = wet._contacts(b"dry", b"wet", {"tile": 1})
    assert len(ground.triangles) == TRIANGLE.size
    assert ground.contains(14, 12, 0.875)
    assert not ground.contains(2, 2, 0.125)
    assert not ground.contains(14, 12, 12)


@pytest.mark.parametrize("flags,expected,reason", [
    ({"bad_index": True}, 1, "invalid vertex"),
    ({"moved": True}, 1, "geometry changed"),
    ({"ambiguous": True}, 1, "ambiguous"),
    ({}, 2, "contact counts"),
])
def test_inconsistent_contacts_are_not_used(monkeypatch, flags, expected, reason):
    def parts(resource):
        options = dict(flags)
        if resource == b"dry":
            options.pop("moved", None)
        return _parts(changed=resource == b"wet", **options)

    monkeypatch.setattr(wet, "physics_parts", parts)
    with pytest.raises(ValueError, match=reason):
        wet._contacts(b"dry", b"wet", {"tile": expected})


@pytest.mark.parametrize("effect", ["day.wet.000", "rain.soaked.100", "day.dry.000", "snow.snow.010"])
def test_legacy_or_unaffected_scene_does_not_read_retail_map(tmp_path, effect):
    scene = parse_scene("fx2." + effect)
    if scene.ground not in {"wet", "soaked"}:
        (tmp_path / "scene_v2/wet_steps").mkdir(parents=True)
    assert wet.load_wet_ground(tmp_path, scene, "de_dust2", tmp_path) is None


@pytest.mark.parametrize("bad", ["patch", "retail", "restored"])
def test_verify_every_input_before_interpreting_physics(tmp_path, monkeypatch, bad):
    folder = tmp_path / "scene_v2/wet_steps"
    folder.mkdir(parents=True)
    (folder / "test.delta").write_bytes(b"patch")
    package = tmp_path / "maps/de_dust2.vpk"
    package.parent.mkdir()
    package.write_bytes(b"map")
    path = "maps/de_dust2/world_physics.vmdl_c"

    def digest(key):
        return sha256(key.encode()).hexdigest() if bad != key else "0" * 64

    row = {
        "entry_path": path, "kind": "main_world_physics_surfaces", "original_size": 6,
        "source_package_relative_path": "maps/de_dust2.vpk", "source_package_size": 3,
        "source_package_sha256": digest("map"), "original_sha256": digest("retail"),
        "payload_size": 8, "payload_sha256": digest("restored"),
        "payload_relative_path": "scene_v2/wet_steps/test",
        "physics_delta": {"format": "kv3-zstd-v1", "size": 5, "sha256": digest("patch")},
    }
    selected = folder, {"source": digest("map")}, {"physics": row, "counts": {"tile": 1}}
    monkeypatch.setattr(wet, "_book", lambda *args: selected)
    entry = SimpleNamespace(length=6, preload=b"")
    monkeypatch.setattr(wet.vpk, "_open_package", lambda p: (None, None, {path: entry}))
    monkeypatch.setattr(wet.vpk, "read_installed_entry", lambda *args: b"retail")
    monkeypatch.setattr(wet, "restore_physics", lambda *args: b"restored")
    monkeypatch.setattr(wet, "_contacts", lambda *args: pytest.fail("Unverified contact data"))
    with pytest.raises(ValueError, match="Changed"):
        wet.load_wet_ground(tmp_path, parse_scene("fx2.day.wet.000"), "de_dust2", tmp_path)


def test_workshop_contact_areas_match_the_thirteen_surveyed_meshes():
    assets = os.environ.get("CS2_INSIGHT_MAPFX_TEST_ROOT") or os.environ.get("MAPFX_SOAKED")
    csgo = os.environ.get("CS2_INSIGHT_MAPFX_TEST_CSGO")
    if not assets or not csgo:
        pytest.skip("Set CS2_INSIGHT_MAPFX_TEST_ROOT and CS2_INSIGHT_MAPFX_TEST_CSGO for retail contacts")
    root = Path(assets) / "weather_effects"
    for name, wet_count, soaked_count in (
        ("de_dust2", 9295, 10448), ("de_mirage", 2230, 2334), ("de_inferno", 9530, 8196),
        ("de_cache", 5573, 4685), ("de_anubis", 2699, 2166), ("de_nuke", 1133, 1153),
        ("de_ancient", 3636, 3636),  # Ancient intentionally uses the same mesh for both.
    ):
        for surface, count in (("wet", wet_count), ("soaked", soaked_count)):
            scene = parse_scene(f"fx2.day.{surface}.000")
            ground = wet.load_wet_ground(root, scene, name, Path(csgo))
            assert len(ground.triangles) == count * TRIANGLE.size, (name, surface)
            if name == "de_dust2":
                assert ground.contains(-1123, -788, 116.5)  # T spawn
                assert ground.contains(1422.5, 1223, -11)  # Long A
                assert not ground.contains(-1123, -788, 140)
