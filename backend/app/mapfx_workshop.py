"""Read-only detection and validation of the MapFX item in the configured Steam library."""
from __future__ import annotations

import hashlib
import json
import re
import zlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath

from . import chroma_skybox_child as vpk
from .env_utils import _steam_install_from_registry
from .mapfx_manifest import ITEM_ID, IncompleteWorkshop, installed_manifest, verify_download

PACK_ENTRY = "materials/map_visual_effects.vpk"
ROOTS = {"chroma_main_maps", "chroma_skybox_children", "map_materials", "weather_effects"}


class MapFxError(RuntimeError):
    pass


def _workshop_folder(cs2_path: str) -> Path | None:
    exe = Path(cs2_path.strip().strip('"'))
    # Keep the configured library path even if the game folder is a junction.
    if not exe.is_absolute() or not exe.is_file():
        return None
    parts = [part.casefold() for part in exe.parts[-7:]]
    if parts[:2] != ["steamapps", "common"] or parts[3:] != ["game", "bin", "win64", "cs2.exe"]:
        return None
    return exe.parents[5] / "workshop" / "content" / "730" / ITEM_ID


def _identity(path: Path) -> tuple[int, int, int, int]:
    stat = path.stat()
    return stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _asset_path(root: Path, key: str) -> Path:
    rel = PurePosixPath(key)
    if (not re.fullmatch(r"[a-z0-9_./-]+", key) or rel.as_posix() != key
            or len(rel.parts) < 2 or rel.parts[0] not in ROOTS
            or any(part.endswith(".") or Path(part).is_reserved() for part in rel.parts)
            or rel.suffix not in {".json", ".vpk", ".zip", ".xz", ".bin", ".vtex_c", ".vpcf_c",
                                  ".vmdl_c", ".vents_c", ".vmat_c", ".vpost_c", ".delta"}):
        raise MapFxError("Invalid MapFX resource path")
    return root.joinpath(*rel.parts)


def _catalog(raw: bytes) -> dict:
    index = json.loads(raw)
    if (not isinstance(index, dict) or str(index["app_id"]) != "730" or index["resource_root"] != "mapfx"
            or str(index["schema_version"]) != "1" or not isinstance(index["files"], dict)
            or not 1 <= len(index["files"]) <= 10000):
        raise MapFxError("Unsupported MapFX index")
    files = index["files"]
    if {name.split("/")[0] for name in files} != ROOTS:
        raise MapFxError("Incomplete MapFX index")
    if any(not isinstance(spec, dict) or type(spec.get("bytes")) is not int or spec["bytes"] < 0
           or not isinstance(spec.get("sha256"), str) or not re.fullmatch("[0-9a-f]{64}", spec["sha256"])
           for spec in files.values()):
        raise MapFxError("Invalid MapFX file metadata")
    if sum(spec["bytes"] for spec in files.values()) > 1024**3:
        raise MapFxError("MapFX resources are too large")
    return files


class _PayloadReader:
    """Read the inner VPK in place, including any prefix held in the outer tree."""

    def __init__(self, stream, offset, entry):
        self.stream = stream
        self.offset = offset
        self.prefix = entry.preload
        self.size = len(self.prefix) + entry.length
        self.pos = 0

    def seek(self, pos):
        if not 0 <= pos <= self.size:
            raise MapFxError("Invalid MapFX offset")
        self.pos = pos

    def read(self, size):
        if self.pos + size > self.size:
            raise MapFxError("Truncated MapFX payload")
        data = self.prefix[self.pos:self.pos + size]
        if len(data) < size:
            self.stream.seek(self.offset + self.pos + len(data) - len(self.prefix))
            data += self.stream.read(size - len(data))
            if len(data) != size:
                raise MapFxError("Incomplete MapFX volume")
        self.pos += size
        return data


def read_pack(directory: Path, stage: Path | None = None, progress=None, *, members=None) -> str:
    """Use identical validation for detection, temporary playback and permanent installs."""
    with directory.open("rb") as stream:
        if vpk._read_header(stream, file_size=directory.stat().st_size).tree_size > 4 * 1024**2:
            raise MapFxError("Oversized Workshop directory")
    header, _, outer = vpk._open_package(directory)
    entry = outer[PACK_ENTRY]
    inline = entry.archive_index == vpk._INLINE_ARCHIVE_INDEX
    source = directory if inline else directory.with_name(f"{ITEM_ID}_{entry.archive_index:03d}.vpk")
    with source.open("rb") as stream:
        reader = _PayloadReader(stream, entry.offset + (header.data_start if inline else 0), entry)
        if reader.size > 1024**3:
            raise MapFxError("MapFX package is too large")
        crc = 0
        while reader.pos < reader.size:
            crc = zlib.crc32(reader.read(min(1024**2, reader.size - reader.pos)), crc)
        if crc != entry.crc32:
            raise MapFxError("MapFX payload checksum mismatch")
        reader.seek(0)
        header = vpk._read_header(reader, file_size=reader.size)
        if header.tree_size > 4 * 1024**2:
            raise MapFxError("Oversized MapFX directory")
        entries = vpk._parse_tree(reader.read(header.tree_size))
        if any(e.archive_index != vpk._INLINE_ARCHIVE_INDEX or e.offset + e.length > header.data_size
               for e in entries.values()):
            raise MapFxError("Invalid MapFX data extent")
        index_entry = entries["mapfx/index.json"]
        if index_entry.length > 8 * 1024**2:
            raise MapFxError("Oversized MapFX index")
        raw = vpk._read_inline_entry(reader, header, index_entry)
        files = _catalog(raw)
        if set(entries) != {"addoninfo.txt", "mapfx/index.json"} | {"mapfx/" + k for k in files}:
            raise MapFxError("MapFX index mismatch")
        for i, (key, spec) in enumerate(files.items(), 1):
            path = _asset_path(stage if stage is not None else Path(), key)
            item = entries["mapfx/" + key]
            if item.length + item.preload_size != spec["bytes"] or item.length > 256 * 1024**2:
                raise MapFxError("Invalid MapFX resource size")
            data = vpk._read_inline_entry(reader, header, item)
            if hashlib.sha256(data).hexdigest() != spec["sha256"]:
                raise MapFxError("MapFX resource checksum mismatch")
            if stage is not None:
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as out:
                    out.write(data)
            if progress:
                progress("extracting", int(100 * i / len(files)))
    if stage is not None:
        (stage / "index.json").write_bytes(raw)
    if members is not None:
        members.update(files)
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class WorkshopCopy:
    index: Path
    version: str
    steam_root: Path | None
    signature: tuple


def _snapshot(folder: Path, steam_root: Path | None) -> WorkshopCopy:
    version, manifest = installed_manifest(folder.parents[4], steam_root)
    files = sorted(folder.iterdir())
    if len(files) > 1002:
        raise MapFxError("Too many Workshop files")
    signature = tuple((path, _identity(path)) for path in [manifest, *files])
    return WorkshopCopy(folder / f"{ITEM_ID}_dir.vpk", version, steam_root, signature)


@lru_cache(maxsize=4)
def _verify_copy(copy: WorkshopCopy):
    # Cache only successful checks, including the identity of every volume and the manifest.
    folder = copy.index.parent
    verify_download(folder.parents[4], copy.version, lambda *_: None, steam_root=copy.steam_root)
    members = set()
    read_pack(copy.index, members=members)
    if _snapshot(folder, copy.steam_root) != copy:
        raise MapFxError("Workshop files changed during verification")
    return frozenset(members)


def scene_members():
    from .snow_vpk import SNOW_MAPS
    yield "weather_effects/scene_v2/off.vpcf_c"
    for name in SNOW_MAPS:
        yield f"weather_effects/scene_v2/{name}.json"


def supports_scene_layers(copy: WorkshopCopy) -> bool:
    return _verify_copy(copy).issuperset(scene_members())


def inspect_workshop(cs2_path: str) -> tuple[str, WorkshopCopy | None]:
    try:
        folder = _workshop_folder(cs2_path)
        if folder is None:
            return "invalid_path", None
        if not folder.is_dir():
            return "missing", None
        if not (folder / f"{ITEM_ID}_dir.vpk").is_file():
            return "incomplete", None
        copy = _snapshot(folder, _steam_install_from_registry())
        _verify_copy(copy)
        return "ready", copy
    except (IncompleteWorkshop, FileNotFoundError, NotADirectoryError, EOFError, vpk.ChromaSkyboxChildError):
        return "incomplete", None
    except (ValueError, KeyError, TypeError, RecursionError, MapFxError):
        return "unrecognized", None
    except OSError:
        return "error", None


def mapfx_status(cs2_path: str) -> str:
    return inspect_workshop(cs2_path)[0]
