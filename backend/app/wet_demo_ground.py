"""Recover wet contact triangles from the hash-pinned physics used by MapFX."""
from __future__ import annotations

from collections import Counter
from hashlib import sha256
from pathlib import Path
import struct
from typing import TYPE_CHECKING

from . import chroma_skybox_child as vpk
from .mapfx_wet_steps import _book
from .snow_assets import safe_path, stored_payload
from .snow_demo_footsteps import SnowGround
from .snow_physics_delta import physics_parts, restore_physics

if TYPE_CHECKING:
    from .mapfx_scene import Scene

_FACE = struct.Struct("<3I")
_POINT = struct.Struct("<3f")


def _tables(resource: bytes, *, wet: bool):
    # Only called for the exact retail and replacement PHYS hashes pinned by
    # _book. KV3 v5 stores field names in buffer 1 and mesh slots in buffer 2.
    parts = physics_parts(resource)
    header, strings, data = next(parts), next(parts), next(parts)
    kv3 = header[-120:]
    string_bytes, = struct.unpack_from("<I", kv3, 28)
    blob_count, blob_bytes = struct.unpack_from("<II", kv3, 56)
    bytes1, bytes2, words, _, _, objects = struct.unpack_from("<6I", kv3, 88)
    names = strings[:string_bytes].split(b"\0")
    mesh, low, high, materials = (
        names.index(k) for k in (b"m_Mesh", b"m_vMin", b"m_vMax", b"m_Materials")
    )
    # The replacement writer emits explicit length 3 for both bounds vectors.
    marker = (struct.pack("<6I", mesh, low, 3, high, 3, materials) if wet
              else struct.pack("<4I", mesh, low, high, materials))
    # Object lengths, byte lane, then the aligned uint32 lane (no uint16 lane).
    start = (objects * 4 + bytes1 + 3) & ~3
    end = start + words * 4
    sizes_at = len(data) - 4 - blob_count * 4
    if bytes2 or end > sizes_at or data[-4:] != b"\x00\xdd\xee\xff":
        raise ValueError("Unexpected wet physics table layout")
    sizes = struct.unpack_from(f"<{blob_count}I", data, sizes_at)
    if sum(sizes) != blob_bytes:
        raise ValueError("Invalid wet physics blob lengths")

    tables = {}
    pos = start
    while (pos := data.find(marker, pos, end)) != -1:
        pos += len(marker)
        if pos % 4 or pos + 4 > end:
            raise ValueError("Invalid wet mesh header")
        count, = struct.unpack_from("<I", data, pos)
        pos += 4
        # Retail compact arrays use auxiliary lanes. No pinned wet recipe
        # changes these tiny meshes. Check all contact counts before use.
        if count < 256:
            continue
        stop = pos + 4 * count
        if stop > end or count in tables:
            raise ValueError("Invalid or ambiguous wet mesh material table")
        tables[count] = memoryview(data)[pos:stop].cast("I")
        pos = stop
    return tables, sizes, parts


def _contacts(original: bytes, replacement: bytes, counts: dict) -> SnowGround:
    before, sizes, blobs = _tables(original, wet=False)
    after, new_sizes, wet_blobs = _tables(replacement, wet=True)
    # The third buffer contains the BVH, indices and vertices. A material-only
    # patch must not move or reorder geometry. Avoid retaining two large copies.
    if before.keys() != after.keys() or sizes != new_sizes:
        raise ValueError("Wet physics mesh layout changed")
    digest = sha256(next(wet_blobs)).digest()
    del wet_blobs
    geometry = next(blobs)
    if sha256(geometry).digest() != digest:
        raise ValueError("Wet physics geometry changed")

    triangles = bytearray()
    hits = Counter()
    for count, src in before.items():
        dst = after[count]
        if src == dst:
            continue
        # Each changed mesh has a unique index-blob length and its vertex
        # blob immediately follows. These are packed, not necessarily aligned.
        length = count * _FACE.size
        if sizes.count(length) != 1:
            raise ValueError("Missing or ambiguous wet triangle indices")
        index = sizes.index(length)
        if index + 1 == len(sizes) or sizes[index + 1] % _POINT.size:
            raise ValueError("Invalid wet vertex buffer")
        faces = sum(sizes[:index])
        vertices = faces + length
        nverts = sizes[index + 1] // _POINT.size
        for i, (old, new) in enumerate(zip(src, dst)):
            if old == new:
                continue
            hits[new] += 1
            for vertex in _FACE.unpack_from(geometry, faces + i * _FACE.size):
                if vertex >= nverts:
                    raise ValueError("Wet triangle references an invalid vertex")
                p = vertices + vertex * _POINT.size
                triangles.extend(geometry[p:p + _POINT.size])
    if not hits or sorted(hits.values()) != sorted(counts.values()):
        raise ValueError("Wet contact counts do not match the selected MapFX recipe")
    return SnowGround(bytes(triangles))


def load_wet_ground(root: Path, scene: Scene, name: str, csgo: Path) -> SnowGround | None:
    """Call before the map is mounted. Older Workshop packs have no wet layer."""
    selected = _book(root, scene, name)
    if selected is None:
        return None
    folder, book, profile = selected
    row = profile["physics"]
    if (row["entry_path"] != f"maps/{name}/world_physics.vmdl_c"
            or row["source_package_relative_path"] != f"maps/{name}.vpk"
            or row["source_package_sha256"] != book["source"]):
        raise ValueError("Mismatched MapFX wet physics source")

    relative, size, stamp = stored_payload(row)
    path = root / safe_path(relative)
    if (not path.is_file() or path.is_symlink() or path.resolve().parent != folder.resolve()
            or path.stat().st_size != size):
        raise ValueError("Invalid wet contact patch")
    patch = path.read_bytes()
    if sha256(patch).hexdigest() != stamp:
        raise ValueError("Changed wet contact patch")

    package = csgo / row["source_package_relative_path"]
    if package.stat().st_size != row["source_package_size"]:
        raise ValueError("Expected the original MapFX map before mounting")
    header, _, entries = vpk._open_package(package)
    entry = entries.get(row["entry_path"])
    if entry is None or entry.length + len(entry.preload) != row["original_size"]:
        raise ValueError("Missing or invalid retail wet physics source")
    original = vpk.read_installed_entry(package, header, entry)
    if sha256(original).hexdigest() != row["original_sha256"]:
        raise ValueError("Changed retail wet physics source")
    replacement = restore_physics(original, patch, row["payload_size"])
    if sha256(replacement).hexdigest() != row["payload_sha256"]:
        raise ValueError("Changed wet physics payload")
    return _contacts(original, replacement, profile["counts"])
