"""Read-only detection and validation of the MapFX item in the configured Steam library."""
from __future__ import annotations

import hashlib
import json
import re
import zlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath
from types import MappingProxyType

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
    members = {}
    read_pack(copy.index, members=members)
    if _snapshot(folder, copy.steam_root) != copy:
        raise MapFxError("Workshop files changed during verification")
    # The recipe hash distinguishes a complete old pack from a newer one
    # missing an entire layer. Reuse the digests already checked by read_pack.
    return MappingProxyType({key: spec["sha256"] for key, spec in members.items()})


def scene_members():
    from .snow_vpk import SNOW_MAPS
    yield "weather_effects/scene_v2/off.vpcf_c"
    for name in SNOW_MAPS:
        yield f"weather_effects/scene_v2/{name}.json"


def dynamic_shadow_members():
    # Optional extension. An older pack still supports all original recipes.
    from .snow_vpk import SNOW_MAPS
    for name in SNOW_MAPS:
        prefix = f"weather_effects/scene_v2/dynamic/{name}"
        yield f"{prefix}.json"
        for suffix in ("6", "7", "14", "15", "6-frost", "14-frost"):
            yield f"{prefix}-night_storm-{suffix}.vents_c"


def supports_dynamic_shadows(copy: WorkshopCopy) -> bool:
    files = _verify_copy(copy)
    return all(key in files for key in dynamic_shadow_members())


def soaked_members():
    from .snow_vpk import SNOW_MAPS
    for name in sorted(SNOW_MAPS - {"de_ancient"}):
        yield f"weather_effects/scene_v2/soaked/{name}.json"


def supports_soaked(copy: WorkshopCopy) -> bool:
    files = _verify_copy(copy)
    return all(key in files for key in soaked_members())


_SAND_FOLDER = "weather_effects/scene_v2/sand/"
_SAND_MANIFEST = _SAND_FOLDER + "manifest.json"


def sand_members(*, flow=False, haze=False, fine=False, terracotta=False, ground_cloud=False, mist=False,
                 nuke_ground=False, cache_fog=False, cache_teal=False):
    from .mapfx_sand import (members, FINE_POST, FLOW_LAYERS, HAZE_TEXTURES, TERRACOTTA_FILES,
                             CLOUD_FILES, MIST_FILES, NUKE_GROUND_TEXTURE, CACHE_CLOUD, CACHE_TEAL_FILES)
    cache_fog = cache_fog or cache_teal
    nuke_ground = nuke_ground or cache_fog
    mist = mist or nuke_ground
    ground_cloud = ground_cloud or mist
    terracotta = terracotta or ground_cloud
    fine = fine or terracotta
    haze = haze or fine
    yield from (_SAND_FOLDER + key for key in members())
    if flow or haze:
        yield from (_SAND_FOLDER + key for key in FLOW_LAYERS.values())
    if haze:
        yield from (_SAND_FOLDER + key for key in HAZE_TEXTURES.values())
    if fine:
        yield _SAND_FOLDER + FINE_POST
    if terracotta:
        yield from (_SAND_FOLDER + key for key in TERRACOTTA_FILES)
    if ground_cloud:
        yield from (_SAND_FOLDER + key for key in CLOUD_FILES)
    if mist:
        yield from (_SAND_FOLDER + key for key in MIST_FILES)
    if nuke_ground:
        yield _SAND_FOLDER + NUKE_GROUND_TEXTURE
    if cache_fog:
        yield _SAND_FOLDER + CACHE_CLOUD
    if cache_teal:
        yield from (_SAND_FOLDER + key for key in CACHE_TEAL_FILES)


def _required_sand_members(files, recipe):
    from .mapfx_sand import (FINE_POST, FLOW_RECIPE, FLOW_LAYERS, HAZE_TEXTURES, TERRACOTTA_FILES,
                             TERRACOTTA_RECIPE, CLOUD_FILES, MIST_FILES, mist_recipes,
                             NUKE_GROUND_RECIPE, NUKE_GROUND_TEXTURE, CACHE_FOG_RECIPE, CACHE_CLOUD,
                             CACHE_TEAL_RECIPE, CACHE_SOFT_RECIPE, CACHE_TEAL_FILES,
                             cloud_recipes, fine_recipes, haze_recipes)
    # A known recipe mandates the entire layer, even if both files are
    # missing. Also reject partially indexed layers on earlier revisions.
    flow = recipe == FLOW_RECIPE or any(_SAND_FOLDER + k in files for k in FLOW_LAYERS.values())
    haze = recipe in haze_recipes() or any(
        _SAND_FOLDER + k in files for k in HAZE_TEXTURES.values())
    fine = recipe in fine_recipes() or _SAND_FOLDER + FINE_POST in files
    clay = recipe == TERRACOTTA_RECIPE or any(_SAND_FOLDER + k in files for k in TERRACOTTA_FILES)
    cloud = recipe in cloud_recipes() or any(
        _SAND_FOLDER + k in files for k in CLOUD_FILES)
    mist = recipe in mist_recipes() or any(_SAND_FOLDER + k in files for k in MIST_FILES)
    teal = recipe in (CACHE_TEAL_RECIPE, CACHE_SOFT_RECIPE) or any(
        _SAND_FOLDER + k in files for k in CACHE_TEAL_FILES)
    cache = recipe == CACHE_FOG_RECIPE or _SAND_FOLDER + CACHE_CLOUD in files
    yard = recipe == NUKE_GROUND_RECIPE or _SAND_FOLDER + NUKE_GROUND_TEXTURE in files
    return sand_members(flow=flow, haze=haze, fine=fine, terracotta=clay, ground_cloud=cloud,
                        mist=mist, nuke_ground=yard, cache_fog=cache, cache_teal=teal)


def supports_sand(copy: WorkshopCopy) -> bool:
    files = _verify_copy(copy)
    if _SAND_MANIFEST not in files:
        return False
    return all(key in files for key in _required_sand_members(files, files[_SAND_MANIFEST]))


def _installed_extension(root: Path, folder: str, members) -> bool:
    # Installed caches can contain unrelated user files. Count only members
    # declared in the pack index, as we do for a subscribed Workshop item.
    if not (root / "weather_effects/scene_v2" / folder).is_dir():
        return False
    try:
        files = json.loads((root / "index.json").read_bytes())["files"]
        if isinstance(files, dict) and callable(members):
            members = members(files)
        return isinstance(files, dict) and all(
            key in files and (root / key).is_file() for key in members
        )
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return False


def has_shadow_assets(root: Path) -> bool:
    return _installed_extension(root, "dynamic", dynamic_shadow_members())


def has_soaked_assets(root: Path) -> bool:
    return _installed_extension(root, "soaked", soaked_members())


def has_sand_assets(root: Path) -> bool:
    path = root / _SAND_MANIFEST
    try:
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 1024**2:
            return False
        recipe = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return False
    return _installed_extension(root, "sand", lambda files: _required_sand_members(files, recipe))


def supports_scene_layers(copy: WorkshopCopy) -> bool:
    files = _verify_copy(copy)
    return all(key in files for key in scene_members())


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
