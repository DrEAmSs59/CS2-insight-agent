import struct

import pytest
import zstandard as zstd

from app.snow_physics_delta import CHUNK, restore_physics
from tools.snow_physics_delta import create_delta


def resource(buffers, level=5):
    frames = [zstd.ZstdCompressor(level=level).compress(data) for data in buffers]
    header = bytearray(120)
    struct.pack_into("<I", header, 0, 0x4b563305)
    struct.pack_into("<I", header, 20, 2)
    struct.pack_into("<I", header, 60, len(buffers[2]))
    struct.pack_into("<4I", header, 72, len(buffers[0]), len(frames[0]), len(buffers[1]), len(frames[1]))
    phys = bytes(header) + b"".join(frames) + b"\x00\xdd\xee\xff"
    return struct.pack("<IHHII4sII", 28+len(phys), 12, 0, 8, 1, b"PHYS", 8, len(phys)) + phys


def test_delta_exact_across_chunk_boundaries_and_rejects_incomplete_or_extra_bytes():
    vertices = bytes(range(256)) * (CHUNK // 128)
    original = resource([b"retail", b"surfaces", vertices])
    accepted = resource([b"winter", b"snow surfaces", vertices[:9000] + b"new faces" + vertices[9000:]])
    patch = create_delta(original, accepted)
    assert restore_physics(original, patch, len(accepted)) == accepted
    for damaged in (patch[:-1], patch + b"x", b"?" + patch[1:]):
        with pytest.raises(ValueError):
            restore_physics(original, damaged, len(accepted))
    with pytest.raises(ValueError):
        restore_physics(original, patch, len(accepted)-1)


def test_wet_delta_roundtrip_leaves_snow_version_unchanged(monkeypatch):
    from tools import snow_physics_delta as builder

    original = resource([b"retail", b"surfaces", b"faces"*20000])
    wet = resource([b"wet", b"new contacts"*5000, b"faces"*20000], level=3)
    # Both formats use identical frames. Only their target compression level differs.
    with monkeypatch.context() as context:
        context.setattr(builder, "MAGIC", b"WPHY\x01")
        patch = create_delta(original, wet)
    assert patch.startswith(b"WPHY")
    assert create_delta(original, original).startswith(b"SPHY")
    assert restore_physics(original, patch, len(wet)) == wet
    with pytest.raises(ValueError):
        restore_physics(original, patch[:-1], len(wet))
