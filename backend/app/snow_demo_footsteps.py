"""Match recorded Demo sounds to the selected snow or wet contact surfaces."""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import math
import os
import struct
import tarfile
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from . import demo_playback_compat as wire
from .demo_baseline_compat import _fields
from .snow_assets import safe_path

logger = logging.getLogger(__name__)
TRIANGLE = struct.Struct("<9f")
PARAM_HEADER = struct.Struct("<IBH")
CELL = 64


def _sound_hash(name: str) -> int:
    """Source 2 sound event name hash (case-insensitive MurmurHash2)."""
    data = name.lower().encode("ascii")
    mask, factor = 0xffffffff, 0x5bd1e995
    result = 0x53524332 ^ len(data)
    end = len(data) - len(data) % 4
    for word, in struct.iter_unpack("<I", data[:end]):
        word = word * factor & mask
        word = (word ^ (word >> 24)) * factor & mask
        result = (result * factor & mask) ^ word
    if end < len(data):
        result = (result ^ int.from_bytes(data[end:], "little")) * factor & mask
    result = (result ^ (result >> 13)) * factor & mask
    return result ^ (result >> 15)


# Retail game_sounds_footsteps uses StepLeft for both feet in these families.
# Ladder, water, items, equipment and silent events have separate semantics.
GROUND_MATERIALS = (
    "Concrete Default Sand Gravel Dirt Grass Mud Tile Wood Wood_Solid Wood_Panel "
    "Wood_Crate WoodBox SolidMetal MetalGrate MetalVent MetalVehicle MetalBarrel "
    "ChainLink MetalRailing Glass Rubber Carpet Cardboard Foliage Drywall Ceiling_Tile "
    "Wood_Basket Plastic_Box Plastic_Barrel Plastic_milkCrate Plastic_autoCover "
    "WetTile WetConcrete WetMud Wet_Sand"
).split()
SNOW_CUES = {
    _sound_hash(f"{family}_{material}.StepLeft"): _sound_hash(f"{family}_Snow.StepLeft")
    for family in ("T", "CT", "Land") for material in GROUND_MATERIALS
}

# Only these T/CT steps have splash children in the pinned wet_steps recipes.
# Dust II uses native slots (WetMud carries gravel); the other maps append
# private aliases. Leave landings, existing wet steps and other sounds alone.
_WET_MATERIALS = {
    "de_ancient": ("Concrete", "Mud", "WoodBox"),
    "de_anubis": ("Concrete", "Dirt", "Sand", "Tile"),
    "de_cache": ("Concrete", "Dirt", "Grass", "Gravel", "MetalBarrel", "SolidMetal", "Tile"),
    "de_inferno": ("Concrete", "Grass", "Gravel", "WoodBox"),
    "de_mirage": ("Concrete", "Dirt", "Sand", "Tile"),
    "de_nuke": ("Concrete", "Gravel"),
}
_DUST2_WET = {"Concrete": "WetConcrete", "Tile": "WetTile", "Sand": "Wet_Sand", "Gravel": "WetMud"}
WET_CUES = {
    name: {
        _sound_hash(f"{team}_{dry}.StepLeft"): _sound_hash(f"{team}_MFXWet_{dry}.StepLeft")
        for team in ("T", "CT") for dry in materials
    } for name, materials in _WET_MATERIALS.items()
}
WET_CUES["de_dust2"] = {
    _sound_hash(f"{team}_{dry}.StepLeft"): _sound_hash(f"{team}_{wet}.StepLeft")
    for team in ("T", "CT") for dry, wet in _DUST2_WET.items()
}


class SnowGround:
    def __init__(self, triangles: bytes):
        self.triangles = triangles
        self.cells = defaultdict(list)
        for i, (ax, ay, _, bx, by, _, cx, cy, _) in enumerate(TRIANGLE.iter_unpack(triangles)):
            for x in range(math.floor(min(ax, bx, cx) / CELL), math.floor(max(ax, bx, cx) / CELL) + 1):
                for y in range(math.floor(min(ay, by, cy) / CELL), math.floor(max(ay, by, cy) / CELL) + 1):
                    self.cells[x, y].append(i * TRIANGLE.size)

    def contains(self, x: float, y: float, z: float) -> bool:
        if not all(map(math.isfinite, (x, y, z))):
            return False
        for offset in self.cells.get((math.floor(x / CELL), math.floor(y / CELL)), ()):
            ax, ay, az, bx, by, bz, cx, cy, cz = TRIANGLE.unpack_from(self.triangles, offset)
            ux, uy, vx, vy = bx - ax, by - ay, cx - ax, cy - ay
            determinant = ux * vy - uy * vx
            if determinant <= 0.001:
                continue
            u = ((x - ax) * vy - (y - ay) * vx) / determinant
            v = (ux * (y - ay) - uy * (x - ax)) / determinant
            if min(u, v, 1 - u - v) >= -1e-6 and abs(z - (az + u * (bz - az) + v * (cz - az))) <= 1.0:
                return True
        return False


def _world_origin(params: bytes):
    offset = 0
    origin = None
    while offset + PARAM_HEADER.size <= len(params):
        key, kind, size = PARAM_HEADER.unpack_from(params, offset)
        offset += PARAM_HEADER.size
        if offset + size > len(params):
            return None
        if key == 0x5a7cce4d:
            if kind != 10 or size != 12 or origin is not None:
                return None
            origin = struct.unpack_from("<fff", params, offset)
        offset += size
    return origin if offset == len(params) else None


def _replacement(body: bytes, ground: SnowGround, cues: dict[int, int]) -> tuple[int, int] | None:
    cue = None
    params = None
    cue_end = 0
    for number, kind, value, _, end in _fields(body):
        if number == 2:
            if kind != 5 or cue is not None:
                return None
            cue = int.from_bytes(value, "little")
            cue_end = end
        elif number == 5:
            if kind != 2 or params is not None:
                return None
            params = value
    target = cues.get(cue)
    if target is None or params is None:
        return None
    origin = _world_origin(params)
    if origin is None or not ground.contains(*origin):
        return None
    return cue_end - 4, target


def _patch_packet(packet: bytes, ground: SnowGround, replaced: Counter,
                  *, cues: dict[int, int] | None = None) -> bytes | None:
    if cues is None:
        cues = SNOW_CUES
    output = None
    for record in wire._parse_netmessages(packet):
        if record.message_type != 208:  # GE_SosStartSoundEvent
            continue
        body = wire._read_unaligned_bytes(packet, record.payload_start_bit, record.payload_size)
        replacement = _replacement(body, ground, cues)
        if replacement is None:
            continue
        offset, new_cue = replacement
        if output is None:
            output = bytearray(packet)
        index, shift = divmod(record.payload_start_bit + offset * 8, 8)
        width = 5 if shift else 4
        word = int.from_bytes(output[index:index + width], "little")
        word = (word & ~(0xffffffff << shift)) | (new_cue << shift)
        output[index:index + width] = word.to_bytes(width, "little")
        replaced[new_cue] += 1
    return bytes(output) if output is not None else None


def _read_footstep_mesh(root: Path, manifest: dict, name: str) -> bytes:
    spec = manifest["maps"][name]["snow_ground"]["demo_footsteps"]
    member = safe_path(f"{name}/demo_footsteps.gz")
    storage = manifest.get("payload_archives")
    if storage is None:
        blob = (root / member).read_bytes()
    else:
        group = storage["groups"][name]
        relative = f"archives/{name}.tar.xz"
        if group["relative_path"] != relative or storage["format"] != "tar.xz":
            raise ValueError(f"Invalid snow archive: {name}")
        # Read just the mesh. Production archives put it first so Demo preparation
        # does not need to materialize the map or shared visual resources.
        with tarfile.open(root / relative, "r|xz") as archive:
            for info in archive:
                if info.name == member:
                    if not info.isfile() or info.issparse() or info.size != spec["size"]:
                        raise ValueError(f"Invalid snow footstep mesh: {name}")
                    with archive.extractfile(info) as stream:
                        blob = stream.read()
                    break
            else:
                raise ValueError(f"Missing snow footstep mesh: {name}")
    if len(blob) != spec["size"] or hashlib.sha256(blob).hexdigest() != spec["sha256"]:
        raise ValueError(f"雪地脚步区域文件校验失败：{name}")
    return blob


def apply_snow_demo_footsteps(path: Path, map_name: str | None = None, *, assets_dir: Path) -> int:
    """Atomically update an already disposable playback copy."""
    from .pov_hud_manager import _detect_chroma_demo_map_name
    from .weather_particle_vpk import TRAIN_SNOW_PROBE_MAP

    name = map_name or _detect_chroma_demo_map_name(path)
    if name == TRAIN_SNOW_PROBE_MAP:
        return 0
    root = assets_dir
    manifest = json.loads((root / "manifest.json").read_bytes())
    ground = SnowGround(gzip.decompress(_read_footstep_mesh(root, manifest, name)))
    return _apply_footsteps(path, name, ground, SNOW_CUES, "snow")


def apply_wet_demo_footsteps(path: Path, map_name: str, ground: SnowGround) -> int:
    """Apply the map's verified wet step aliases to a disposable playback copy."""
    cues = WET_CUES.get(map_name)
    if not cues:
        return 0
    return _apply_footsteps(path, map_name, ground, cues, "wet")


def _apply_footsteps(path: Path, name: str, ground: SnowGround,
                     cues: dict[int, int], surface: str) -> int:
    original_stat = wire._stat_fingerprint(path.stat())
    counts = Counter()
    temp = tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.{surface}-", suffix=".tmp", delete=False)
    temp_path = Path(temp.name)
    try:
        with temp as writer, path.open("rb") as reader:
            wire._rewrite_stream(
                reader, writer, drop_legacy_type138=False,
                transform_packet_data=lambda packet: _patch_packet(packet, ground, counts, cues=cues),
            )
            if counts:
                writer.flush()
                os.fsync(writer.fileno())
        if counts:
            if wire._stat_fingerprint(path.stat()) != original_stat:
                raise ValueError("脚步处理期间 Demo 副本发生变化")
            os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)
    changed = sum(counts.values())
    logger.info("Demo %s footsteps: map=%s replaced=%d", surface, name, changed)
    return changed
